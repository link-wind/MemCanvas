"""Run the SciCanvas-Hard corpus and matched single-component ablations."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from statistics import mean
from typing import Any

from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime import (
    ChatMessage,
    CostTracker,
    LLMProvider,
    LLMResponse,
    ModelPricing,
    TaskState,
    ToolCall,
    ToolSpec,
)
from memcanvas_eval.backends.retrieval import FastEmbedder, TextEmbedder

from benchmarks.scicanvas.autonomous import AutonomousTask
from benchmarks.scicanvas.hard_tasks import build_hard_tasks
from benchmarks.scicanvas.verifier import verify_answer
from experiments.autonomous_authoring import (
    COMPOSER,
    COMPOSITION_CANVAS,
    RESEARCH_SYSTEM_PROMPT,
    AuthoredTopic,
    TopicGraph,
    author_topic,
    authored_graphs,
    runtime,
    seed_topic_graphs,
)
from experiments.probe_budget import (
    MAX_PROBE_USD,
    MAX_SWEEP_USD,
    MeteredProbeProvider,
    ProbeBudget,
    ProbeLimitReached,
)
from experiments.run_autonomous import (
    PILOT_BACKENDS,
    PILOT_MODELS,
    POLICIES,
    STANDARD_BACKENDS,
    CompositionResult,
    ReadOnlyMemory,
    memory_for_arm,
    reasoning_effort,
    write_json,
)
from experiments.run_eval import _load_gateway

GRAPH_BACKENDS = frozenset((*POLICIES, "flat_graph"))
EMBEDDING_BACKENDS = frozenset({"dense_rag", "raptor", "amem"})
ABLATIONS = tuple(name for name in POLICIES if name != "memcanvas")
PRESETS = {
    "pilot": PILOT_BACKENDS,
    "full": (*STANDARD_BACKENDS, *ABLATIONS),
    "ablations": ("memcanvas", *ABLATIONS),
}
_PAPER = r"P-[0-9A-F]{8}-\d{4}"
_DOC_START = re.compile(rf"^\[({_PAPER}#[^\]]+)\]\n", re.MULTILINE)


class _HashEmbedder:
    """Small deterministic lexical embedding for offline integration runs."""

    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]:
        _ = query
        result = []
        for text in texts:
            vector = [0.0] * 128
            for term in re.findall(r"\w+", text.casefold()):
                digest = hashlib.blake2s(term.encode(), digest_size=2).digest()
                vector[digest[0] % len(vector)] += 1 if digest[1] % 2 else -1
            result.append(tuple(vector))
        return result


class DryRunProvider:
    """Exercise the runtime, indexing and authoring without answering from an answer key."""

    def __init__(self, model: str) -> None:
        self.model = model

    def generate(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
    ) -> LLMResponse:
        _ = temperature
        instruction = messages[0].content
        prompt = next(message.content for message in messages if message.role == "user")
        tool_names = {tool.name for tool in tools}
        outputs = [message for message in messages if message.role == "tool"]
        calls = []
        if "upsert_node" in tool_names:
            content, calls = self._author(prompt, outputs)
        elif instruction.startswith("Create an atomic research memory note"):
            title = prompt.partition("\n")[0]
            content = json.dumps({"context": title, "keywords": [], "tags": []})
        elif instruction.startswith("Organize a Zettelkasten"):
            content = '{"links":[],"updates":[]}'
        elif instruction.startswith("Summarize these passages"):
            content = " ".join(prompt.split()[:160])
        else:
            search_tool = next(
                (name for name in ("search_memory", "search_files") if name in tool_names), None
            )
            if search_tool and not outputs:
                calls = [
                    ToolCall(
                        id="dry_search",
                        name=search_tool,
                        arguments={"query": prompt.splitlines()[0], "limit": 5},
                    )
                ]
            visible = "\n".join(
                message.content for message in messages[1:] if message.role != "user"
            )
            content = json.dumps({"supporting_citations": sorted(set(re.findall(_PAPER, visible)))})
        return LLMResponse(
            content="" if calls else content,
            tool_calls=calls,
            prompt_tokens=estimate_tokens(
                json.dumps([m.model_dump(exclude_none=True) for m in messages])
                + json.dumps([t.model_dump() for t in tools])
            ),
            completion_tokens=estimate_tokens(
                content if not calls else json.dumps([call.model_dump() for call in calls])
            ),
        )

    @staticmethod
    def _author(prompt: str, outputs: list[ChatMessage]) -> tuple[str, list[ToolCall]]:
        canvas = re.search(r" in (\w+)\. The empty canvas", prompt)[1]
        if not outputs:
            docs = _DOC_START.split(prompt.partition("SOURCE DOCUMENTS\n")[2])[1:]
            nodes = [
                dict(
                    node_id=f"entry_{index:04d}",
                    kind="evidence",
                    title=body.splitlines()[0],
                    content=body.strip(),
                    source_ref=ref,
                )
                for index, (ref, body) in enumerate(zip(docs[::2], docs[1::2], strict=True), 1)
            ]
            return "", [
                ToolCall(
                    id="dry_author",
                    name="upsert_node",
                    arguments={"canvas_id": canvas, "expected_rev": 0, "nodes": nodes},
                )
            ]
        if len(outputs) == 1:
            revision = json.loads(outputs[0].content)["data"]["revision"]
            return "", [
                ToolCall(
                    id="dry_pack",
                    name="pack_canvas",
                    arguments={
                        "canvas_id": canvas,
                        "expected_rev": revision,
                        "contract": {
                            "purpose": "Extractive source index",
                            "exported_node_ids": ["entry_0001"],
                        },
                    },
                )
            ]
        return '{"status":"packed"}', []


def run_hard_arm(
    name: str,
    output: Path,
    task: AutonomousTask,
    graphs: dict[str, TopicGraph],
    provider: LLMProvider,
    pricing: ModelPricing,
    embedder: TextEmbedder,
    *,
    working_budget: int = 640,
    max_steps: int = 5,
    authored: dict[str, AuthoredTopic] | None = None,
    amem_max_notes: int | None = None,
) -> CompositionResult:
    """Run one composition arm with the same inputs and system prompt across backends."""
    if name == "amem" and amem_max_notes is not None and len(task.chunks) > amem_max_notes:
        raise ValueError(
            f"A-Mem needs {len(task.chunks)} notes for the full corpus. "
            f"--amem-max-notes is {amem_max_notes}."
        )
    tracker = CostTracker(
        input_cost_per_1m=pricing.input_per_1m,
        output_cost_per_1m=pricing.output_per_1m,
        cache_read_cost_per_1m=pricing.cache_read_per_1m,
    )
    # Use the existing arm factory, allowing configurable steps and compact A-Mem indexing.
    with memory_for_arm(
        name,
        output,
        task,
        graphs,
        provider,
        embedder,
        tracker,
        compact_amem_neighbors=True,
    ) as (backend, index_details):
        run = runtime(
            ReadOnlyMemory(backend),
            provider,
            pricing,
            system_prompt=RESEARCH_SYSTEM_PROMPT,
        ).run_task(
            agent_id=COMPOSER,
            task_state=TaskState(
                task_id=task.task_id,
                canvas_id=COMPOSITION_CANVAS,
                query=task.query,
            ),
            task_prompt=task.task_prompt,
            working_budget=working_budget,
            max_steps=max_steps,
        )
    author_costs = (
        [record.run.cost for record in authored.values()]
        if authored and name in GRAPH_BACKENDS
        else []
    )
    return CompositionResult(
        run=run,
        score=verify_answer(task, run),
        indexing=tracker.summary,
        authoring_tokens=sum(cost.total_llm_tokens for cost in author_costs),
        authoring_usd=sum(cost.estimated_cost_usd for cost in author_costs),
        index_details={
            **index_details,
            "input_papers": len({chunk.doc_id for chunk in task.chunks}),
        },
    )


def _load_authored(
    output: Path,
    task: AutonomousTask,
    provider: LLMProvider,
    pricing: ModelPricing,
) -> dict[str, AuthoredTopic]:
    authored = {}
    for topic in task.topics:
        checkpoint = output / f"{topic.topic_id}.json"
        if checkpoint.exists():
            record = AuthoredTopic.model_validate_json(checkpoint.read_text(encoding="utf-8"))
        else:
            record = author_topic(topic, provider, pricing)
        if record.capsule is None:
            raise ValueError(f"Agent A did not pack {task.task_id}/{topic.topic_id}.")
        if not checkpoint.exists():
            write_json(checkpoint, record.model_dump(mode="json"))
        authored[topic.topic_id] = record
    return authored


_METRICS = (
    ("task_success", "准确率"),
    ("constraint_satisfaction", "约束满足"),
    ("negative_transfer_rate", "负迁移"),
    ("conflict_detection_rate", "冲突检测"),
    ("citation_recall", "引用召回"),
    ("missed_expansion_rate", "漏展开"),
)


def _row_metrics(row: dict[str, Any]) -> dict[str, float]:
    result = row["result"]
    score = result["score"]
    run = result["run"]["cost"]
    indexing = result["indexing"]
    return {
        **{key: float(score[key]) for key, _ in _METRICS},
        "tokens": sum(cost["prompt_tokens"] + cost["completion_tokens"] for cost in (run, indexing))
        + result["authoring_tokens"],
        "usd": sum(cost["estimated_cost_usd"] for cost in (run, indexing))
        + result["authoring_usd"],
    }


def _report(
    output: Path,
    rows: list[dict[str, Any]],
    errors: dict[str, str],
    *,
    mode: str,
    graph_mode: str,
    spend: list,
) -> None:
    headers = " | ".join(label for _, label in _METRICS)
    lines = [
        f"# SciCanvas-Hard · {mode} · {graph_mode}",
        "",
        "比率对已完成的模型与任务组合取平均。Token 与 USD 包含建库和下游运行。"
        "自主模式下，每个图后端计入其复用的主题作者成本，实际支出见共享账本。",
    ]
    if mode == "dryrun":
        lines.append("离线提供者用于检查运行流程。评分仅反映这套确定性提供者的输出。")
    lines.extend(
        [
            "",
            f"| 后端 | 已完成 | {headers} | Token | 估算 USD |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    groups = {
        name: {(r["model"], r["task_id"]): _row_metrics(r) for r in rows if r["backend"] == name}
        for name in dict.fromkeys(r["backend"] for r in rows)
    }
    for name, indexed in groups.items():
        group = indexed.values()
        rates = " | ".join(f"{mean(r[key] for r in group):.1%}" for key, _ in _METRICS)
        tokens, usd = (sum(r[key] for r in group) for key in ("tokens", "usd"))
        lines.append(f"| {name} | {len(group)} | {rates} | {tokens:,} | ${usd:.5f} |")

    lines.extend(
        [
            "",
            "## 单组件消融相对 MemCanvas 的差值",
            "",
            "仅比较相同模型和任务的配对结果。比率差以百分点表示，Token 和 USD 为每对平均差。",
            "",
            f"| 消融 | 配对数 | {headers} | Token | USD |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    baseline = groups.get("memcanvas", {})
    for name in ABLATIONS:
        arm = groups.get(name, {})
        pairs = baseline.keys() & arm.keys()
        if pairs:
            deltas = {
                key: mean(arm[pair][key] - baseline[pair][key] for pair in sorted(pairs))
                for key in (*[key for key, _ in _METRICS], "tokens", "usd")
            }
            rates = " | ".join(f"{100 * deltas[key]:+.1f}" for key, _ in _METRICS)
            lines.append(
                f"| {name} | {len(pairs)} | {rates} | {deltas['tokens']:+.0f} "
                f"| {deltas['usd']:+.5f} |"
            )
    if errors:
        lines.extend(["", "## 未完成", "", *(f"- `{key}` {msg}" for key, msg in errors.items())])
    write_json(
        output / "results.json",
        {
            "mode": mode,
            "graph_mode": graph_mode,
            "rows": rows,
            "errors": errors,
        },
    )
    write_json(output / "spend.json", spend)
    (output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("dryrun", "live"), default="dryrun")
    parser.add_argument("--graph-mode", choices=("extractive", "autonomous"), default="extractive")
    parser.add_argument("--preset", choices=PRESETS, default="pilot")
    parser.add_argument("--backends", nargs="+", choices=PRESETS["full"])
    parser.add_argument("--models", nargs="+", default=PILOT_MODELS)
    parser.add_argument("--task-limit", type=int)
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument(
        "--papers-per-task", type=int, choices=range(60, 151), default=72, metavar="60..150"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--working-budget", type=int, default=640)
    parser.add_argument("--max-steps", type=int, default=5)
    parser.add_argument(
        "--amem-max-notes",
        type=int,
        help="Fail the A-Mem arm if the complete corpus would exceed this many notes.",
    )
    parser.add_argument("--budget-db", type=Path)
    parser.add_argument("--allow-sweep-budget", action="store_true")
    parser.add_argument("--budget-usd", type=float, default=0.49)
    parser.add_argument("--budget-max-calls", type=int, default=10_000)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--providers-toml")
    parser.add_argument("--local-embeddings", action="store_true")
    parser.add_argument("--embedding-cache", type=Path, default=Path(".cache/fastembed"))
    args = parser.parse_args(argv)

    for name in ("working_budget", "max_steps", "task_limit", "amem_max_notes"):
        value = getattr(args, name)
        if value is not None and value < 1:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    tasks = build_hard_tasks(seed=args.seed, papers_per_task=args.papers_per_task)
    if args.task_ids:
        unknown = set(args.task_ids) - {task.task_id for task in tasks}
        if unknown:
            parser.error(f"Unknown task IDs: {', '.join(sorted(unknown))}")
        tasks = tuple(task for task in tasks if task.task_id in args.task_ids)
    tasks = tasks[: args.task_limit]
    backends = tuple(dict.fromkeys(args.backends or PRESETS[args.preset]))
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    corpus_key = f"hard-v1-{args.mode}-{args.seed}-{args.papers_per_task}"
    arm_key = f"{args.graph_mode}-{args.working_budget}-{args.max_steps}"
    rows = []
    errors: dict[str, str] = {}
    budget = None
    gateway = None
    embedder: TextEmbedder | None = None
    offline_embedder = _HashEmbedder()
    try:
        if args.mode == "live":
            path = args.budget_db or output / "api_budget.db"
            path.parent.mkdir(parents=True, exist_ok=True)
            budget = ProbeBudget(
                path, args.budget_usd, max_calls=args.budget_max_calls,
                max_limit_usd=MAX_SWEEP_USD if args.allow_sweep_budget else MAX_PROBE_USD,
            )
            gateway = _load_gateway(args.providers_toml, None, "magpie")
        for model in dict.fromkeys(args.models):
            model_key = hashlib.sha256(model.encode()).hexdigest()[:16]
            root = output / "checkpoints" / corpus_key / model_key
            pricing = ModelPricing()
            provider: LLMProvider | None = DryRunProvider(model) if gateway is None else None
            for task in tasks:
                authored = {}
                graphs: dict[str, TopicGraph] | None = None
                graph_error = None
                for name in backends:
                    key = f"{model}/{task.task_id}/{name}"
                    work = root / task.task_id / arm_key / name
                    checkpoint = work / "result.json"
                    try:
                        if checkpoint.exists():
                            result = CompositionResult.model_validate_json(
                                checkpoint.read_text(encoding="utf-8"),
                            )
                        else:
                            if provider is None:
                                assert gateway is not None and budget is not None
                                client, profile = gateway.resolve(
                                    model,
                                    provider_name="magpie",
                                    reasoning_effort=reasoning_effort(model),
                                    cache_dir=output / "llm_cache",
                                )
                                if profile.model_id != model or not profile.supports_tools:
                                    raise ValueError(f"Expected native tool-calling model {model}.")
                                pricing = profile.pricing
                                provider = MeteredProbeProvider(
                                    client,
                                    pricing,
                                    budget,
                                    retry_reasoning="deepseek" not in model.casefold(),
                                )
                            if name in GRAPH_BACKENDS and graph_error is not None:
                                raise ValueError(graph_error)
                            if name in GRAPH_BACKENDS and graphs is None:
                                try:
                                    if args.graph_mode == "autonomous":
                                        authored = _load_authored(
                                            root / task.task_id / "authors",
                                            task,
                                            provider,
                                            pricing,
                                        )
                                        graphs = authored_graphs(authored)
                                    else:
                                        graphs = seed_topic_graphs(
                                            task,
                                            include_source_relations=True,
                                        )
                                except ProbeLimitReached:
                                    raise
                                except (RuntimeError, ValueError) as exc:
                                    graph_error = str(exc)
                                    raise
                            if name in EMBEDDING_BACKENDS and embedder is None:
                                embedder = (
                                    FastEmbedder(
                                        cache_dir=args.embedding_cache,
                                        local_files_only=args.local_embeddings,
                                    )
                                    if gateway is not None
                                    else offline_embedder
                                )
                            result = run_hard_arm(
                                name,
                                work,
                                task,
                                graphs if graphs is not None else {},
                                provider,
                                pricing,
                                embedder or offline_embedder,
                                working_budget=args.working_budget,
                                max_steps=args.max_steps,
                                authored=authored,
                                amem_max_notes=args.amem_max_notes,
                            )
                            write_json(checkpoint, result.model_dump(mode="json"))
                        rows.append(
                            dict(
                                model=model,
                                task_id=task.task_id,
                                backend=name,
                                result=result.model_dump(mode="json"),
                            )
                        )
                        print(f"{key}: pass={result.score.task_success}", flush=True)
                    except ProbeLimitReached:
                        raise
                    except (RuntimeError, ValueError) as exc:
                        errors[key] = str(exc)
                        print(f"{key}: {exc}", file=sys.stderr)
    except (RuntimeError, ValueError, KeyError) as exc:
        errors["run"] = str(exc)
        print(exc, file=sys.stderr)
    finally:
        _report(
            output,
            rows,
            errors,
            mode=args.mode,
            graph_mode=args.graph_mode,
            spend=budget.totals() if budget else [],
        )
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
