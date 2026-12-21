"""Ingest, verify, or run RealSciCanvas with a single persistent ProbeBudget."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

from memcanvas_eval.runtime import CostTracker, TaskState
from memcanvas_eval.runtime.gateway import ProviderConfig, ProviderGateway
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_eval.backends.retrieval import BGE_MODEL, FastEmbedder

from benchmarks.real_scicanvas.evaluator import (
    BACKENDS,
    SYSTEM_PROMPT,
    build_graphs,
    make_topics,
    memory_for_real_scicanvas,
    stuffing_tokens,
)
from benchmarks.real_scicanvas.loader import Corpus, ingest_corpus, load_corpus, load_manifest
from benchmarks.real_scicanvas.verifier import BoundTask, bind_tasks, task_coverage, verify_answer
from benchmarks.scicanvas.autonomous import AuthoringTopic
from experiments.autonomous_authoring import (
    COMPOSER,
    COMPOSITION_CANVAS,
    AuthoredTopic,
    author_topic,
    runtime,
)
from experiments.probe_budget import (
    MAX_SWEEP_USD,
    MeteredProbeProvider,
    ProbeBudget,
    ProbeLimitReached,
)
from experiments.run_autonomous import (
    PILOT_MODELS,
    POLICIES,
    ReadOnlyMemory,
    model_output_name,
    reasoning_effort,
    write_json,
)

MAGPIE_URL = "http://127.0.0.1:3425/v1"
MAX_CHECKPOINT3_USD = 1.20
DEFAULT_WORKSPACE = Path("workspaces/real_scicanvas")


def magpie_gateway() -> ProviderGateway:
    return ProviderGateway(providers={
        "magpie": ProviderConfig(
            name="magpie", base_url=MAGPIE_URL, default_api_key="magpie", max_retries=0,
        )
    })


def _load(args: argparse.Namespace) -> int:
    papers = load_manifest()
    args.workspace.mkdir(parents=True, exist_ok=True)
    with MemCanvasWorkspace(args.workspace / "memcanvas.db") as workspace:
        failures = (
            ingest_corpus(
                workspace.store, args.workspace, papers, local_pdfs=args.from_pdfs,
                download=not args.no_download, timeout=args.timeout,
            )
            if args.command == "ingest" else {}
        )
        corpus = load_corpus(workspace.store, args.workspace, papers, strict=False)
    tasks, unbound = bind_tasks(corpus)
    report = {
        "candidate_pdfs": len(papers),
        "verified_pdfs": len(corpus.papers),
        "indexed_chunks": len(corpus.chunks),
        "category_coverage": corpus.coverage,
        "verified_documents": [
            doc.model_dump(mode="json") for doc in corpus.documents.values()
        ],
        "task_coverage": task_coverage(tasks),
        "rubric_citations": {task.spec.task_id: task.evidence_refs for task in tasks},
        "unbound_tasks": unbound,
        "ingestion_failures": failures,
    }
    if args.report:
        write_json(args.report, report)
    print(json.dumps({k: report[k] for k in (
        "candidate_pdfs", "verified_pdfs", "indexed_chunks", "category_coverage", "task_coverage"
    )}, ensure_ascii=False))
    if args.allow_partial:
        return 0
    corpus.require_full_coverage()
    if unbound or not 15 <= len(tasks) <= 20:
        raise ValueError(f"Incomplete verified task suite: {unbound}")
    return 0


def _capture_arm(
    args: argparse.Namespace,
    corpus: Corpus,
    tasks: tuple[BoundTask, ...],
    model: str,
    provider: MeteredProbeProvider,
    embedder: FastEmbedder,
    errors: dict[str, str],
    results: list[dict[str, Any]],
) -> None:
    topics = make_topics(corpus)
    output = args.output_dir / model_output_name(model, args.models)
    pricing = provider.pricing
    needs_graphs = set(args.backends) & {*POLICIES, "flat_graph"}
    graphs = None
    graph_error = None
    corpus_tokens = stuffing_tokens(topics)

    def author(topic: AuthoringTopic) -> AuthoredTopic:
        path = output / "authoring" / f"{topic.topic_id}.json"
        if path.exists():
            return AuthoredTopic.model_validate_json(path.read_bytes())
        result = author_topic(topic, provider, pricing)
        write_json(path, result.model_dump(mode="json"))
        return result

    for name in args.backends:
        if name == "long_context" and corpus_tokens > args.max_context_tokens:
            results.extend(dict(
                model=model, backend=name, task_id=task.spec.task_id,
                status="context_limit", full_corpus_tokens=corpus_tokens,
            ) for task in tasks)
            continue
        arm = output / name
        pending = []
        for task in tasks:
            path = arm / f"{task.spec.task_id}.json"
            if path.exists():
                results.append(json.loads(path.read_bytes()))
            else:
                pending.append((task, path))
        if not pending:
            continue
        try:
            if name in needs_graphs and graphs is None and graph_error is None:
                try:
                    graphs = build_graphs(
                        topics, author if args.index_mode == "autonomous" else None
                    )
                except ProbeLimitReached:
                    raise
                except (RuntimeError, ValueError) as exc:
                    graph_error = str(exc)
            if name in POLICIES and graph_error:
                raise ValueError(graph_error)

            tracker = CostTracker(
                input_cost_per_1m=pricing.input_per_1m, output_cost_per_1m=pricing.output_per_1m,
                cache_read_cost_per_1m=pricing.cache_read_per_1m,
            )
            with TemporaryDirectory(prefix="real-scicanvas-") as temp:
                with memory_for_real_scicanvas(
                    name, Path(temp), corpus, topics, graphs or {}, provider, embedder, tracker,
                    max_context_tokens=args.max_context_tokens,
                ) as backend:
                    agent = runtime(ReadOnlyMemory(backend), provider, pricing,
                                    system_prompt=SYSTEM_PROMPT)
                    for task, path in pending:
                        run = agent.run_task(
                            agent_id=COMPOSER,
                            task_state=TaskState(
                                task_id=task.spec.task_id, canvas_id=COMPOSITION_CANVAS,
                                query=task.spec.question,
                            ),
                            task_prompt=task.prompt,
                            working_budget=args.working_budget, max_steps=8,
                            max_total_tokens=max(65_000, args.max_context_tokens)
                            if name == "long_context" else 65_000,
                        )
                        score = verify_answer(task, corpus, run.final_answer)
                        row = dict(
                            model=model, backend=name, task_id=task.spec.task_id,
                            status="complete", run=run.model_dump(mode="json"),
                            score=score.model_dump(mode="json"),
                        )
                        write_json(path, row)
                        results.append(row)
                        print(f"{model} {name} {task.spec.task_id}: {score.passed}", flush=True)
            write_json(arm / "indexing.json", {
                "index_mode": args.index_mode if name in needs_graphs else None,
                "source_chunks": len(corpus.chunks),
                "used_authored_edges": name in needs_graphs and args.index_mode == "autonomous"
                and graph_error is None,
                "indexing": tracker.summary.model_dump(mode="json"),
            })
        except ProbeLimitReached:
            raise
        except (RuntimeError, ValueError) as exc:
            errors[f"{model}/{name}"] = str(exc)
            print(f"{model}/{name}: {exc}", file=sys.stderr)


def _format_summary(
    args: argparse.Namespace, results: list[dict[str, Any]], errors: dict[str, str]
) -> str:
    def rate(numerator: int, denominator: int) -> str:
        return f"{numerator}/{denominator} ({numerator / denominator:.1%})" if denominator else "—"

    lines = ["# RealSciCanvas", ""]
    for model in args.models:
        lines.extend([f"## {model}", ""])
        metrics: dict[str, list[str]] = {
            name: [] for name in (
                "Task Pass", "Criteria Supported", "Paper Coverage", "Hallucination Rate",
                "Avg Steps", "Query Tokens", "Query USD", "context_limit",
            )
        }
        for backend in args.backends:
            rows = [row for row in results if row["model"] == model and row["backend"] == backend]
            runs = [row["run"] for row in rows if row["status"] == "complete"]
            scores = [row["score"] for row in rows if row["status"] == "complete"]
            hallucinations = [
                score["hallucination_rate"] for score in scores
                if score["hallucination_rate"] is not None
            ]
            cells = (
                rate(sum(score["passed"] for score in scores), len(scores)),
                rate(sum(score["supported_criteria"] for score in scores),
                     sum(score["expected_criteria"] for score in scores)),
                f"{mean(score['paper_coverage'] for score in scores):.1%}" if scores else "—",
                f"{mean(hallucinations):.1%}" if hallucinations else "—",
                f"{mean(run['steps_taken'] for run in runs):.1f}" if runs else "—",
                str(sum(run["cost"]["prompt_tokens"] + run["cost"]["completion_tokens"]
                        for run in runs)) if runs else "—",
                f"${sum(run['cost']['estimated_cost_usd'] for run in runs):.5f}" if runs else "—",
                str(sum(row["status"] == "context_limit" for row in rows)),
            )
            for values, cell in zip(metrics.values(), cells, strict=True):
                values.append(cell)
        lines.append("| Metric | " + " | ".join(args.backends) + " |")
        lines.append("|---|" + "---:|" * len(args.backends))
        lines.extend(
            "| " + " | ".join((name, *values)) + " |" for name, values in metrics.items()
        )
        lines.append("")
    if errors:
        lines.extend(["## Incomplete arms", ""])
        lines.extend(f"- `{key}` {msg}" for key, msg in errors.items())
    return "\n".join(lines) + "\n"


def _run(args: argparse.Namespace) -> int:
    with MemCanvasWorkspace(args.workspace / "memcanvas.db") as workspace:
        corpus = load_corpus(workspace.store, args.workspace, load_manifest())
    tasks, unbound = bind_tasks(corpus)
    if unbound or not 15 <= len(tasks) <= 20:
        raise ValueError(f"Incomplete verified task suite: {unbound}")
    tasks = tasks[:args.limit]
    budget_path = (args.budget_db or args.output_dir / "api_budget.db").resolve()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    budget_path.parent.mkdir(parents=True, exist_ok=True)
    budget = ProbeBudget(
        budget_path, args.budget_usd, max_calls=100_000,
        max_limit_usd=MAX_SWEEP_USD if args.allow_sweep_budget else MAX_CHECKPOINT3_USD,
    )
    manifest = {
        "protocol": "real-scicanvas-v1",
        "models": args.models,
        "papers": {doc.id: doc.metadata["pdf_sha256"] for doc in corpus.documents.values()},
        "task_sha256": hashlib.sha256(
            json.dumps([asdict(task) for task in tasks], sort_keys=True).encode()
        ).hexdigest(),
        "task_ids": [task.spec.task_id for task in tasks],
        "backends": args.backends,
        "index_mode": args.index_mode,
        "working_budget": args.working_budget,
        "max_context_tokens": args.max_context_tokens,
        "max_steps": 8,
        "embedding": BGE_MODEL,
        "budget_db": str(budget_path),
        "budget_usd": args.budget_usd,
    }
    manifest_path = args.output_dir / "manifest.json"
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_bytes())
        if args.allow_sweep_budget:
            previous["budget_usd"] = args.budget_usd
        if previous != manifest:
            raise ValueError("This directory contains a RealSciCanvas run with other settings.")
    write_json(manifest_path, manifest)
    gateway = magpie_gateway()
    results, errors = [], {}
    try:
        discovered = gateway.discover_models("magpie")
        if missing := set(args.models) - discovered.keys():
            raise ValueError(f"Magpie did not advertise the requested models: {sorted(missing)}.")
        embedder = FastEmbedder(
            cache_dir=args.embedding_cache, local_files_only=args.local_embeddings
        )
        for model in args.models:
            client, profile = gateway.resolve(
                model, provider_name="magpie", reasoning_effort=reasoning_effort(model),
                cache_dir=args.output_dir / "llm_cache",
            )
            if profile.model_id != model or not profile.supports_tools:
                raise ValueError(f"Expected native tool calling on {model}.")
            provider = MeteredProbeProvider(
                client, profile.pricing, budget, retry_reasoning="deepseek" not in model.casefold(),
            )
            _capture_arm(args, corpus, tasks, model, provider, embedder, errors, results)
    except (ProbeLimitReached, ValueError, RuntimeError) as exc:
        errors["run"] = str(exc)
        print(exc, file=sys.stderr)
    finally:
        write_json(args.output_dir / "results.json", {"results": results, "errors": errors})
        write_json(args.output_dir / "spend.json", {
            "budget_db": str(budget_path), "limit_usd": args.budget_usd,
            "scope": "shared ledger" if args.budget_db else "local ledger",
            "requests": budget.totals(),
        })
        (args.output_dir / "summary.md").write_text(
            _format_summary(args, results, errors), encoding="utf-8"
        )
    return int(bool(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("ingest", "verify", "run"):
        cli = sub.add_parser(command)
        cli.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
        if command != "run":
            cli.add_argument("--allow-partial", action="store_true")
            cli.add_argument("--report", type=Path)
        if command == "ingest":
            cli.add_argument("--from-pdfs", action="append", type=Path, default=[])
            cli.add_argument("--no-download", action="store_true")
            cli.add_argument("--timeout", type=float, default=30)
        if command == "run":
            cli.add_argument("--output-dir", type=Path, required=True)
            cli.add_argument("--budget-db", type=Path)
            cli.add_argument("--allow-sweep-budget", action="store_true")
            cli.add_argument("--budget-usd", type=float, default=MAX_CHECKPOINT3_USD)
            cli.add_argument("--models", nargs="+", default=[PILOT_MODELS[0]])
            cli.add_argument("--backends", nargs="+", choices=BACKENDS, default=list(BACKENDS))
            cli.add_argument("--index-mode", choices=("structured", "autonomous"),
                             default="autonomous")
            cli.add_argument("--limit", type=int, default=5)
            cli.add_argument("--working-budget", type=int, default=1600)
            cli.add_argument("--max-context-tokens", type=int, default=160_000)
            cli.add_argument("--embedding-cache", type=Path, default=Path(".cache/fastembed"))
            cli.add_argument("--local-embeddings", action="store_true")
    args = parser.parse_args()
    if args.command == "run":
        cap = MAX_SWEEP_USD if args.allow_sweep_budget else MAX_CHECKPOINT3_USD
        if not 0 < args.budget_usd <= cap:
            parser.error(f"Use a budget in (0, ${cap:.2f}].")
        if min(args.limit, args.working_budget, args.max_context_tokens) < 1:
            parser.error("Task limit, working budget and context cap must be positive.")
        args.backends = list(dict.fromkeys(args.backends))
        args.models = list(dict.fromkeys(args.models))
    try:
        return _run(args) if args.command == "run" else _load(args)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
