"""Run the official LongMemEval adapter with resumable per-arm checkpoints."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import tempfile
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime import (
    ChatMessage,
    LLMProvider,
    LLMResponse,
    ModelPricing,
    ToolCall,
    ToolSpec,
)
from memcanvas_eval.backends.retrieval import BGE_MODEL, FastEmbedder

from benchmarks.longmemeval.evaluator import (
    LONGMEMEVAL_SYSTEM_PROMPT,
    MAX_CONTEXT_TOKENS,
    LongMemEvalResult,
    evaluate_longmemeval_arm,
)
from benchmarks.longmemeval.loader import (
    DATASET_FILES,
    DATASET_ROOT,
    DEFAULT_CACHE,
    DEFAULT_MAX_CHARS,
    DEFAULT_QUESTION_TYPES,
    LongMemEvalTask,
    load_longmemeval_tasks,
)
from experiments.probe_budget import (
    MAX_PROBE_USD,
    MAX_SWEEP_USD,
    MeteredProbeProvider,
    ProbeBudget,
    ProbeLimitReached,
)
from experiments.run_autonomous import PILOT_MODELS, STANDARD_BACKENDS, reasoning_effort, write_json
from experiments.run_eval import _load_gateway


class DryRunEmbedder:
    """Deterministic lexical embedding for offline plumbing checks."""

    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]:
        vectors = []
        for text in texts:
            vector = [0.0] * 64
            for token in re.findall(r"\w+", text.casefold()):
                slot = hashlib.blake2b(token.encode(), digest_size=1).digest()[0] % len(vector)
                vector[slot] += 1.0
            vectors.append(tuple(vector))
        return vectors


class DryRunProvider:
    """Exercise the actual indexing and query paths without a model call."""

    def __init__(self, model: str) -> None:
        self.model = model

    def generate(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
    ) -> LLMResponse:
        system = messages[0].content
        tool_names = {tool.name for tool in tools}
        calls = []
        if system == LONGMEMEVAL_SYSTEM_PROMPT:
            content = '{"answer":"Dry-run placeholder","supporting_session_ids":[]}'
        elif "Create an atomic research memory note" in system:
            content = '{"context":"Dated conversation record","keywords":[],"tags":[]}'
        elif "Organize a Zettelkasten" in system:
            content = '{"links":[],"updates":[]}'
        elif "pack_canvas" in tool_names:
            names = re.search(r"in (epoch_\d+)\.", messages[2].content)
            source = re.search(r"\[(S-\d+#c\d+)\]", messages[2].content)
            assert names is not None and source is not None
            args: dict[str, Any] = {"canvas_id": names[1]}
            if not any(message.role == "tool" for message in messages):
                tool_name = "upsert_node"
                args.update(
                    expected_rev=0,
                    node_id="record",
                    kind="evidence",
                    title="Dated conversation record",
                    source_ref=source[1],
                )
            else:
                tool_name = "pack_canvas"
                args.update(
                    expected_rev=1,
                    contract={
                        "purpose": "Dated conversation records",
                        "exported_node_ids": ["record"],
                    },
                )
            content = ""
            calls = [ToolCall(id=tool_name, name=tool_name, arguments=args)]
        else:
            content = "Dated conversation records"
        return LLMResponse(
            content=content,
            tool_calls=calls,
            prompt_tokens=sum(estimate_tokens(message.content) for message in messages),
            completion_tokens=estimate_tokens(
                content + "".join(json.dumps(call.arguments) for call in calls)
            ),
        )


def _task_fingerprint(task: LongMemEvalTask) -> str:
    text = json.dumps(
        asdict(task),
        default=lambda chunk: chunk.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(text.encode()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _judges(models: tuple[str, ...], explicit: str | None) -> dict[str, str]:
    return {
        name: explicit or next(other for other in (*models, *PILOT_MODELS) if other != name)
        for name in models
    }


def _live_providers(
    args: argparse.Namespace,
    budget: ProbeBudget,
    judges: dict[str, str],
) -> tuple[dict[str, tuple[LLMProvider, ModelPricing]], dict[str, Any]]:
    gateway = _load_gateway(args.providers_toml, None, "magpie")
    providers: dict[str, tuple[LLMProvider, ModelPricing]] = {}
    profiles = {}
    provider_options = {"provider_name": "magpie"} if args.allow_sweep_budget else {}
    for model in dict.fromkeys((*args.models, *judges.values())):
        client, profile = gateway.resolve(
            model, reasoning_effort=reasoning_effort(model),
            cache_dir=args.output_dir / "llm_cache",
            **provider_options,
        )
        if args.allow_sweep_budget and profile.model_id != model:
            raise ValueError(f"Expected Magpie model {model}, got {profile.model_id}.")
        if model in args.models and not profile.supports_tools:
            raise ValueError(f"Expected native tool calling for model {profile.model_id}.")
        providers[model] = (
            MeteredProbeProvider(
                client,
                profile.pricing,
                budget,
                retry_reasoning="deepseek" not in profile.model_id.casefold(),
            ),
            profile.pricing,
        )
        profiles[model] = profile.model_dump(mode="json")
    for model, judge in judges.items():
        if providers[model][0].model == providers[judge][0].model:
            raise ValueError(f"Select an independent judge for {model}.")
    return providers, profiles


def _checkpoint_path(output: Path, model: str, task_id: str, backend: str) -> Path:
    key = hashlib.sha256(json.dumps([model, task_id, backend]).encode()).hexdigest()
    return output / "checkpoints" / f"{key}.json"


def _format_summary(
    args: argparse.Namespace,
    tasks: tuple[LongMemEvalTask, ...],
    results: dict[str, dict[str, dict[str, LongMemEvalResult]]],
    errors: list[dict[str, str]],
) -> str:
    lines = [
        f"# LongMemEval · {args.split} · {args.mode}",
        "",
        f"{len(tasks)} sampled tasks. MemCanvas index mode: `{args.memcanvas_index_mode}`.",
        "Session recall averages the coverage of annotated sessions among cited IDs. "
        "Abstention questions are excluded from recall.",
        "Cost columns show estimated LLM usage, including cached outputs. "
        "The budget ledger is recorded in `spend.json`.",
    ]
    if args.mode == "dryrun":
        lines.append("Dry-run responses are placeholders for checking the evaluation pipeline.")
    else:
        lines.append(
            "Accuracy uses the judge verdict when available and the local heuristic otherwise."
        )
    for category in (None, *dict.fromkeys(args.question_types)):
        expected = sum(category is None or task.question_type == category for task in tasks)
        lines.extend(
            [
                "",
                f"## {category or 'Overall'}",
                "",
                "| Model | Backend | Completed | Accuracy | Judged | Session recall | "
                "Index tokens | Query tokens | Judge tokens | Index USD | Query USD | "
                "Judge USD | Total USD |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for model in args.models:
            for backend in args.backends:
                rows = [
                    arm[backend]
                    for arm in results.get(model, {}).values()
                    if backend in arm
                    and (category is None or arm[backend].question_type == category)
                ]
                n = len(rows)
                accuracy = f"{sum(row.score.final_correct for row in rows) / n:.1%}" if n else "—"
                judged = sum(row.score.judge_correct is not None for row in rows)
                recalls = [
                    row.score.session_recall for row in rows if row.score.session_recall is not None
                ]
                recall = f"{sum(recalls) / len(recalls):.1%}" if recalls else "—"
                phases = (
                    [row.indexing for row in rows],
                    [row.run.cost for row in rows],
                    [row.judging for row in rows],
                )
                tokens = [sum(cost.total_llm_tokens for cost in phase) for phase in phases]
                usd = [sum(cost.estimated_cost_usd for cost in phase) for phase in phases]
                cells = [
                    f"`{model}`",
                    f"`{backend}`",
                    f"{n}/{expected}",
                    accuracy,
                    str(judged),
                    recall,
                    *(str(value) for value in tokens),
                    *(f"${value:.5f}" for value in (*usd, sum(usd))),
                ]
                lines.append("| " + " | ".join(cells) + " |")
    if errors:
        lines.extend(["", "## Incomplete arms", ""])
        for error in errors:
            lines.append(
                f"- `{error['model']}` / `{error['task_id']}` / `{error['backend']}` "
                f"— {error['message']}"
            )
    return "\n".join(lines) + "\n"


def _run(args: argparse.Namespace) -> int:
    tasks = load_longmemeval_tasks(
        args.cache_dir,
        args.split,
        args.question_types,
        args.limit,
        args.seed,
        allow_download=args.mode == "live" and not args.no_download,
        granularity=args.granularity,
        max_chars=args.max_chars,
    )
    output = args.output_dir
    budget_path = (args.budget_db or output / "api_budget.db").resolve()
    budget = None
    profiles: dict[str, Any] = {}
    judges = {}
    if args.mode == "live":
        budget_path.parent.mkdir(parents=True, exist_ok=True)
        budget = ProbeBudget(
            budget_path, args.budget_usd, max_calls=100_000,
            max_limit_usd=MAX_SWEEP_USD if args.allow_sweep_budget else MAX_PROBE_USD,
        )
        judges = _judges(args.models, args.judge_model)
        providers, profiles = _live_providers(args, budget, judges)
    else:
        providers = {model: (DryRunProvider(model), ModelPricing()) for model in args.models}

    manifest = {
        "protocol": "longmemeval-v1",
        "dataset": f"{DATASET_ROOT}/{DATASET_FILES[args.split]}",
        "split": args.split,
        "question_types": list(args.question_types),
        "limit": args.limit,
        "seed": args.seed,
        "tasks": {task.question_id: _task_fingerprint(task) for task in tasks},
        "mode": args.mode,
        "models": list(args.models),
        "profiles": profiles,
        "judges": judges,
        "backends": list(args.backends),
        "system_prompt": LONGMEMEVAL_SYSTEM_PROMPT,
        "working_budget": args.working_budget,
        "max_steps": args.max_steps,
        "max_context_tokens": MAX_CONTEXT_TOKENS,
        "memcanvas_index_mode": args.memcanvas_index_mode,
        "granularity": args.granularity,
        "max_chars": args.max_chars,
        "embedding": BGE_MODEL if budget else "dryrun-lexical",
        "budget_db": str(budget_path) if budget else None,
    }
    manifest_path = output / "manifest.json"
    if manifest_path.exists() and _read_json(manifest_path) != manifest:
        raise ValueError("This output directory already contains a run with different settings.")
    write_json(manifest_path, manifest)

    results: dict[str, dict[str, dict[str, LongMemEvalResult]]] = {}
    errors: list[dict[str, str]] = []
    pending = []
    for model in args.models:
        results[model] = {}
        for task in tasks:
            res = results[model][task.question_id] = {}
            for backend in args.backends:
                path = _checkpoint_path(output, model, task.question_id, backend)
                if path.exists():
                    res[backend] = LongMemEvalResult.model_validate_json(path.read_bytes())
                else:
                    pending.append((model, task, backend, path))
    try:
        needs_embeddings = any(name in {"dense_rag", "raptor", "amem"} for _, _, name, _ in pending)
        embedder = (
            FastEmbedder(cache_dir=args.embedding_cache, local_files_only=args.local_embeddings)
            if budget and needs_embeddings
            else DryRunEmbedder()
        )
        for model, task, backend, path in pending:
            try:
                provider, pricing = providers[model]
                with tempfile.TemporaryDirectory(prefix="longmemeval-") as tmp:
                    result = evaluate_longmemeval_arm(
                        backend,
                        Path(tmp),
                        task,
                        provider,
                        pricing,
                        embedder,
                        working_budget=args.working_budget,
                        max_steps=args.max_steps,
                        memcanvas_index_mode=args.memcanvas_index_mode,
                        judge=providers[judges[model]] if model in judges else None,
                    )
                write_json(path, result.model_dump(mode="json"))
                results[model][task.question_id][backend] = result
                print(f"{model} {task.question_id} {backend}: complete", flush=True)
            except (RuntimeError, ValueError) as exc:
                errors.append(
                    dict(model=model, task_id=task.question_id, backend=backend, message=str(exc))
                )
                print(f"{model} {task.question_id} {backend}: {exc}", flush=True)
                if isinstance(exc, ProbeLimitReached):
                    break
    finally:
        write_json(
            output / "results.json",
            {
                "results": {
                    model: {
                        task_id: {name: row.model_dump(mode="json") for name, row in arms.items()}
                        for task_id, arms in per_task.items()
                    }
                    for model, per_task in results.items()
                },
                "errors": errors,
            },
        )
        write_json(
            output / "spend.json",
            {
                "budget_db": str(budget_path) if budget else None,
                "limit_usd": args.budget_usd if budget else 0.0,
                "scope": "ledger (shared when --budget-db is used)" if budget else "dryrun",
                "requests": budget.totals() if budget else [],
            },
        )
        summary = output / "summary.md"
        temporary = summary.with_suffix(".tmp")
        temporary.write_text(_format_summary(args, tasks, results, errors), encoding="utf-8")
        temporary.replace(summary)
    return int(bool(errors))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("dryrun", "live"), default="dryrun")
    parser.add_argument("--split", choices=tuple(DATASET_FILES), default="s")
    parser.add_argument("--question-types", nargs="+", default=DEFAULT_QUESTION_TYPES)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--backends", nargs="+", choices=STANDARD_BACKENDS, default=STANDARD_BACKENDS
    )
    parser.add_argument("--models", nargs="+", default=PILOT_MODELS)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget-db", type=Path)
    parser.add_argument("--allow-sweep-budget", action="store_true")
    parser.add_argument(
        "--budget-usd",
        type=float,
        default=MAX_PROBE_USD,
        help=f"Shared USD envelope (default cap {MAX_PROBE_USD}).",
    )
    parser.add_argument("--providers-toml")
    parser.add_argument("--judge-model", help="Independent judge model. Defaults to a pilot peer.")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--no-download", action="store_true")
    parser.add_argument("--embedding-cache", type=Path, default=Path(".cache/fastembed"))
    parser.add_argument("--local-embeddings", action="store_true")
    parser.add_argument("--working-budget", type=int, default=1600)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument(
        "--memcanvas-index-mode", choices=("structured", "autonomous"), default="structured"
    )
    parser.add_argument("--granularity", choices=("turn_window", "session"), default="turn_window")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    args = parser.parse_args(argv)
    if min(args.working_budget, args.max_steps, args.limit, args.max_chars) < 1:
        parser.error("Working budget, max steps, sample limit and chunk size must be positive.")
    args.backends = tuple(dict.fromkeys(args.backends))
    args.models = tuple(dict.fromkeys(args.models))
    args.output_dir.mkdir(parents=True, exist_ok=True)

    # Keep one checkpoint writer per output directory, including across processes.
    with closing(sqlite3.connect(args.output_dir / ".run.lock", timeout=0)) as lock:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            parser.error("Another LongMemEval runner is using this output directory.")
        return _run(args)


if __name__ == "__main__":
    raise SystemExit(main())
