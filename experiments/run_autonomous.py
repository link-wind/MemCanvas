"""Run the four-hop autonomous authoring probe or its high-compression counterpart."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from memcanvas_eval.backends import AblationPolicy, MemCanvasBackend
from memcanvas.domain.models import CompiledContext, NodeRef
from memcanvas_eval.runtime import (
    AgentRunResult,
    CostSummary,
    CostTracker,
    LLMProvider,
    MemoryBackend,
    ModelPricing,
    TaskState,
    ToolResult,
    ToolSpec,
)
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_eval.backends import (
    AMemBackend,
    DenseRAGBackend,
    FilesystemBackend,
    FlatGraphBackend,
    LongContextBackend,
    RAPTORBackend,
)
from memcanvas_eval.backends.retrieval import BGE_MODEL, FastEmbedder, TextEmbedder
from pydantic import BaseModel, Field

from benchmarks.scicanvas.autonomous import AutonomousTask, TopicCorpus, build_four_hop_probe
from benchmarks.scicanvas.verifier import TaskScore, verify_answer
from experiments.autonomous_authoring import (
    COMPOSER,
    COMPOSITION_CANVAS,
    AuthoredTopic,
    TopicGraph,
    audit_topic,
    author_topic,
    authored_graphs,
    judge_contract_semantics,
    materialize_authored_capsules,
    materialize_capsules,
    runtime,
)
from experiments.probe_budget import (
    MAX_PROBE_USD,
    MAX_SWEEP_USD,
    MeteredProbeProvider,
    ProbeBudget,
    ProbeLimitReached,
)
from experiments.run_eval import _load_gateway

PILOT_MODELS = ("workbuddy/deepseek-v4.1-flash", "workbuddy/glm-5.3-flash")
COMPOSITION_MAX_STEPS = 8
STANDARD_BACKENDS = ("memcanvas", "long_context", "dense_rag", "raptor", "amem", "flat_graph",
                     "filesystem")
POLICIES = {
    "memcanvas": AblationPolicy(),
    "without_linter": AblationPolicy(enable_lint=False),
    "without_hints": AblationPolicy(enable_expansion_hints=False),
    "without_conflict_closure": AblationPolicy(conflict_aware_expand=False),
    "without_hint_suppression": AblationPolicy(enable_session_aware_hint_suppression=False),
    "without_typed_edges": AblationPolicy(enable_edges=False),
}
PILOT_BACKENDS = (*STANDARD_BACKENDS, "without_linter")
_READ_TOOLS = frozenset({"inspect", "search_memory", "list_dir", "read_file", "search_files"})


def reasoning_effort(model: str) -> str:
    return "none" if "deepseek" in model.casefold() else "low"


def model_output_name(model: str, models: list[str] | tuple[str, ...]) -> str:
    """Keep existing checkpoint paths unless model IDs share a directory name."""
    leaf = model.rsplit("/", 1)[-1]
    if leaf in {"", ".", ".."} or sum(
        name.rsplit("/", 1)[-1].casefold() == leaf.casefold() for name in models
    ) > 1:
        return f"model-{hashlib.sha256(model.encode()).hexdigest()[:16]}"
    return leaf


class CompositionResult(BaseModel):
    run: AgentRunResult
    score: TaskScore
    indexing: CostSummary
    authoring_tokens: int = 0
    authoring_usd: float = 0.0
    index_details: dict[str, Any] = Field(default_factory=dict)


class ReadOnlyMemory:
    def __init__(self, backend: MemoryBackend) -> None:
        self.backend = backend
        self.name = backend.name

    def compile_working_context(
        self, agent_id: str, task_state: TaskState, budget: int
    ) -> CompiledContext:
        return self.backend.compile_working_context(agent_id, task_state, budget)

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        return [tool for tool in self.backend.get_tool_specs(agent_id) if tool.name in _READ_TOOLS]

    def execute_tool(self, agent_id: str, tool_name: str, args: dict[str, Any]) -> ToolResult:
        if tool_name not in _READ_TOOLS:
            return ToolResult(ok=False, error={"message": "Composition tools are read-only."})
        if tool_name == "inspect" and isinstance(self.backend, MemCanvasBackend):
            args = {**args, "via_canvas_id": COMPOSITION_CANVAS}
        result = self.backend.execute_tool(agent_id, tool_name, args)
        return result.model_copy(update={"trace_id": None})


def _populate_flat(
    backend: FlatGraphBackend, task: TopicCorpus, graphs: dict[str, TopicGraph]
) -> None:
    workspace = backend.workspace
    canvas_id = backend.ensure_global_canvas(COMPOSER)
    by_source = {chunk.source_ref: f"doc_{index}" for index, chunk in enumerate(task.chunks, 1)}
    _, revision = workspace.canvas.upsert_nodes_batch(
        COMPOSER,
        canvas_id,
        expected_rev=0,
        nodes=[
            dict(
                node_id=by_source[chunk.source_ref],
                kind="evidence",
                source_ref=chunk.source_ref,
                title=chunk.text.splitlines()[0],
                content=chunk.text,
            )
            for chunk in task.chunks
        ],
    )
    links: dict[tuple[str, str, str], dict[str, str]] = {}
    for graph in graphs.values():
        refs = {node.id: node.source_ref for node in graph.snapshot.nodes}
        for edge in graph.snapshot.edges:
            src_id, dst_id = (NodeRef.parse(ref).node_id for ref in (edge.src_ref, edge.dst_ref))
            src, dst = (by_source.get(refs.get(node_id) or "") for node_id in (src_id, dst_id))
            if src and dst and src != dst:
                links[(src, dst, edge.relation)] = dict(
                    src_ref=f"{canvas_id}@HEAD:{src}",
                    dst_ref=f"{canvas_id}@HEAD:{dst}",
                    relation=edge.relation,
                    rationale=edge.rationale,
                )
    if links:
        workspace.canvas.link_nodes_batch(
            COMPOSER, canvas_id, expected_rev=revision, links=list(links.values())
        )


@contextmanager
def memory_for_arm(
    name: str,
    output: Path,
    task: TopicCorpus,
    graphs: dict[str, TopicGraph],
    provider: LLMProvider,
    embedder: TextEmbedder,
    tracker: CostTracker,
    *,
    max_context_tokens: int = 120_000,
    compact_amem_neighbors: bool = False,
) -> Iterator[tuple[MemoryBackend, dict[str, Any]]]:
    if name in POLICIES:
        with MemCanvasWorkspace() as workspace:
            capsules = materialize_capsules(workspace, task, graphs, POLICIES[name])
            yield (
                MemCanvasBackend(workspace, name=name, policy=POLICIES[name]),
                {
                    "capsules": {
                        key: value.model_dump(mode="json") for key, value in capsules.items()
                    }
                },
            )
    elif name == "flat_graph":
        with MemCanvasWorkspace() as workspace:
            flat = FlatGraphBackend(workspace)
            _populate_flat(flat, task, graphs)
            yield flat, {}
    elif name == "filesystem":
        filesystem = FilesystemBackend(output / "corpus_files")
        try:
            for topic_index, topic in enumerate(task.topics, 1):
                folder = f"volume_{topic_index:03d}"
                entries = []
                for passage_index, chunk in enumerate(topic.chunks, 1):
                    filename = f"entry_{passage_index:04d}.md"
                    filesystem.write_markdown(
                        f"{folder}/{filename}", f"[{chunk.source_ref}]\n{chunk.text}"
                    )
                    entries.append(f"- [{chunk.text.splitlines()[0]}]({filename})")
                filesystem.write_markdown(
                    f"{folder}/README.md", f"# {topic.title}\n" + "\n".join(entries)
                )
            yield filesystem, {}
        finally:
            filesystem.close()
    elif name == "long_context":
        yield LongContextBackend(task.chunks, max_context_tokens=max_context_tokens), {}
    elif name == "dense_rag":
        yield DenseRAGBackend(task.chunks, embedder=embedder), {"top_k": 20}
    elif name == "raptor":
        tree = RAPTORBackend(task.chunks, provider=provider, embedder=embedder, tracker=tracker)
        yield tree, {"layer_sizes": [len(level) for level in tree.layers], "top_k": tree.top_k}
    elif name == "amem":
        amem = AMemBackend(task.chunks, provider=provider, embedder=embedder, tracker=tracker,
                           compact_neighbors=compact_amem_neighbors)
        yield (
            amem,
            {
                "note_count": len(amem.attributes),
                "link_count": sum(len(note.links) for note in amem.passages.values()) // 2,
                "evolution_count": amem.evolution_count,
                "top_k": amem.top_k,
                "compact_neighbors": compact_amem_neighbors,
            },
        )
    else:
        raise ValueError(f"Unknown backend {name!r}")


def run_composition_arm(
    name: str,
    output: Path,
    task: AutonomousTask,
    authored: dict[str, AuthoredTopic],
    provider: LLMProvider,
    pricing: ModelPricing,
    embedder: TextEmbedder,
    working_budget: int,
    *,
    graphs: dict[str, TopicGraph] | None = None,
) -> CompositionResult:
    tracker = CostTracker(
        input_cost_per_1m=pricing.input_per_1m,
        output_cost_per_1m=pricing.output_per_1m,
        cache_read_cost_per_1m=pricing.cache_read_per_1m,
    )
    if graphs is None:
        graphs = authored_graphs(authored)
    with memory_for_arm(
        name,
        output,
        task,
        graphs,
        provider,
        embedder,
        tracker,
        compact_amem_neighbors=len(task.chunks) > 20,
    ) as (
        backend,
        info,
    ):
        run = runtime(ReadOnlyMemory(backend), provider, pricing).run_task(
            agent_id=COMPOSER,
            task_state=TaskState(
                task_id=task.task_id, canvas_id=COMPOSITION_CANVAS, query=task.query
            ),
            task_prompt=task.task_prompt,
            working_budget=working_budget,
            max_steps=COMPOSITION_MAX_STEPS,
        )
    authors = (
        [entry.run.cost for entry in authored.values()]
        if name in POLICIES or (name == "flat_graph")
        else []
    )
    return CompositionResult(
        run=run,
        score=verify_answer(task, run),
        indexing=tracker.summary,
        authoring_tokens=sum(cost.total_llm_tokens for cost in authors),
        authoring_usd=sum(cost.estimated_cost_usd for cost in authors),
        index_details=info,
    )


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def run_model(
    output: Path,
    task: AutonomousTask,
    provider: LLMProvider,
    pricing: ModelPricing,
    embedder: TextEmbedder,
    working_budget: int,
    backends: tuple[str, ...],
    *,
    semantic_judge: tuple[LLMProvider, ModelPricing] | None = None,
) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    authored = {}
    for topic in task.topics:
        checkpoint = output / f"author_{topic.topic_id}.json"
        if checkpoint.exists():
            record = AuthoredTopic.model_validate_json(checkpoint.read_text(encoding="utf-8"))
        else:
            record = author_topic(topic, provider, pricing)
            write_json(checkpoint, record.model_dump(mode="json"))
        authored[topic.topic_id] = record
        print(f"{provider.model} {topic.topic_id}: packed={record.capsule is not None}", flush=True)

    linted = {}
    if all(record.capsule for record in authored.values()):
        with MemCanvasWorkspace() as workspace:
            linted = materialize_authored_capsules(workspace, task, authored, POLICIES["memcanvas"])
    audits = [
        audit_topic(topic, authored[topic.topic_id], linted.get(topic.topic_id))
        for topic in task.topics
    ]
    write_json(output / "audit.json", audits)

    results, errors = {}, {}
    for name in backends:
        if name in POLICIES and not linted:
            errors[name] = "At least one source topic was not packed by Agent A."
            continue
        checkpoint = output / f"compose_{name}.json"
        try:
            if checkpoint.exists():
                result = CompositionResult.model_validate_json(
                    checkpoint.read_text(encoding="utf-8")
                )
            else:
                result = run_composition_arm(
                    name, output, task, authored, provider, pricing, embedder, working_budget
                )
                write_json(checkpoint, result.model_dump(mode="json"))
            results[name] = result.model_dump(mode="json")
            print(f"{provider.model} {name}: pass={result.score.task_success}", flush=True)
        except ProbeLimitReached:
            raise
        except (RuntimeError, ValueError) as exc:
            errors[name] = str(exc)
            print(f"{provider.model} {name}: {exc}", flush=True)
    model_results = {"audit": audits, "results": results, "errors": errors}
    write_json(output / "results.json", model_results)
    if semantic_judge:
        judge, judge_pricing = semantic_judge
        for topic, audit in zip(task.topics, audits, strict=True):
            checkpoint = output / "semantic" / f"{topic.topic_id}.json"
            if checkpoint.exists() and "error" not in json.loads(checkpoint.read_bytes()):
                continue
            tracker = CostTracker(
                input_cost_per_1m=judge_pricing.input_per_1m,
                output_cost_per_1m=judge_pricing.output_per_1m,
                cache_read_cost_per_1m=judge_pricing.cache_read_per_1m,
            )
            try:
                result = judge_contract_semantics(topic, authored[topic.topic_id], audit,
                                                  judge, tracker)
            except ProbeLimitReached:
                raise
            except (RuntimeError, ValueError) as exc:
                errors[f"semantic_{topic.topic_id}"] = str(exc)
                result = {"topic_id": topic.topic_id, "judgments": [], "error": str(exc),
                          "unjudged": audit["authored_risk_count"]}
            write_json(checkpoint, {**result, "cost": tracker.summary.model_dump()})
        write_json(output / "results.json", model_results)
    return model_results


def format_report(models: dict[str, Any], spend: list[dict[str, Any]], *, mode: str) -> str:
    def fraction(n: int, d: int) -> str:
        return f"{n}/{d} ({n / d:.1%})" if d else "—"

    lines = [
        f"# 自主写作探针 · {mode}",
        "",
        "探针使用一项四主题合成任务。主题作者只收到本主题的原文片段。",
        "抽取召回以预标注关系为分母。结构遗漏以 Agent A 实际写入的关键关系为分母。",
        "救漏要求 linter 将遗漏关系的证据节点写入系统引用。分母为结构遗漏数。",
        "",
        "| 模型 | 打包主题 | 抽取召回 | 自然结构遗漏率 | Linter 救漏率 | Full · 无 Linter |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for model, row in models.items():
        counts = {
            key: sum(topic[key] for topic in row["audit"])
            for key in (
                "packed",
                "ground_count",
                "extracted_count",
                "authored_risk_count",
                "omission_count",
                "rescued_count",
            )
        }
        verdicts = [
            f"{int(row['results'][name]['score']['task_success'])}/1"
            if name in row["results"]
            else "—"
            for name in ("memcanvas", "without_linter")
        ]
        lines.append(
            f"| `{model}` | {counts['packed']}/{len(row['audit'])} | "
            f"{fraction(counts['extracted_count'], counts['ground_count'])} | "
            f"{fraction(counts['omission_count'], counts['authored_risk_count'])} | "
            f"{fraction(counts['rescued_count'], counts['omission_count'])} | "
            f"{' · '.join(verdicts)} |"
        )
    for model, row in models.items():
        lines.extend(
            [
                "",
                f"## {model}",
                "",
                "| 后端 | 通过 | 负迁移 | 下游 Token | 建库 Token | 总估算 USD |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for name, result in row["results"].items():
            score, index = result["score"], result["indexing"]
            build_tokens = index["prompt_tokens"] + index["completion_tokens"]
            build_tokens += result["authoring_tokens"]
            usd = (
                score["estimated_cost_usd"] + index["estimated_cost_usd"] + result["authoring_usd"]
            )
            lines.append(
                f"| `{name}` | {int(score['task_success'])}/1 | "
                f"{score['negative_transfer_rate']:.1%} "
                f"| {score['total_llm_tokens']} | {build_tokens} | ${usd:.5f} |"
            )
        for name, error in row["errors"].items():
            lines.append(f"\n`{name}` 执行未完成。{error}")
    total = sum(float(row["usd"]) for row in spend)
    reserved = sum(float(row["usd"]) for row in spend if row["status"] == "reserved")
    calls = sum(int(row["calls"]) for row in spend if row["status"] != "cached")
    lines.extend(
        [
            "",
            f"发起 {calls} 次 API 请求。按 Magpie 用量估算 ${total - reserved:.5f}，"
            f"待确认用量预留 ${reserved:.5f}，预算账本合计 ${total:.5f}。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--providers-toml")
    parser.add_argument("--models", nargs="+", default=list(PILOT_MODELS))
    parser.add_argument("--budget-db", type=Path)
    parser.add_argument("--allow-sweep-budget", action="store_true")
    parser.add_argument("--budget-usd", type=float, default=0.49)
    parser.add_argument("--max-calls", type=int, default=2000)
    parser.add_argument("--working-budget", type=int, default=640)
    parser.add_argument("--embedding-cache", type=Path, default=Path(".cache/fastembed"))
    parser.add_argument("--local-embeddings", action="store_true")
    parser.add_argument("--task", choices=("four-hop", "high-compression"), default="four-hop")
    parser.add_argument(
        "--backends", nargs="+", choices=tuple(dict.fromkeys((*PILOT_BACKENDS, *POLICIES)))
    )
    args = parser.parse_args()

    task = build_four_hop_probe(high_compression=args.task == "high-compression")
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    gateway = _load_gateway(args.providers_toml, None, "magpie")
    profiles = {}
    clients = {}
    for name in dict.fromkeys(args.models):
        client, profile = gateway.resolve(
            name, provider_name="magpie", reasoning_effort=reasoning_effort(name),
            cache_dir=output / "llm_cache",
        )
        if profile.model_id != name or not profile.supports_tools:
            raise ValueError(f"Expected native tool-calling model {name}, got {profile.model_id}.")
        clients[name] = client
        profiles[name] = profile

    manifest = dict(
        protocol="autonomous-v2",
        task_id=task.task_id,
        task_sha256=hashlib.sha256(
            json.dumps(
                asdict(task), default=lambda model: model.model_dump(mode="json"), sort_keys=True
            ).encode()
        ).hexdigest(),
        models=[profile.model_dump(mode="json") for profile in profiles.values()],
        embedding=BGE_MODEL,
        working_budget=args.working_budget,
        max_steps=COMPOSITION_MAX_STEPS,
        budget_usd=args.budget_usd,
        backends=args.backends or list(PILOT_BACKENDS),
    )
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if args.allow_sweep_budget:
            previous["budget_usd"] = args.budget_usd
        if previous != manifest:
            raise ValueError("This directory already contains a probe with different settings.")
    write_json(manifest_path, manifest)
    budget_path = args.budget_db or (output / "api_budget.db")
    budget_path.parent.mkdir(parents=True, exist_ok=True)
    budget = ProbeBudget(
        budget_path, args.budget_usd, max_calls=args.max_calls,
        max_limit_usd=MAX_SWEEP_USD if args.allow_sweep_budget else MAX_PROBE_USD,
    )
    embedder = FastEmbedder(cache_dir=args.embedding_cache, local_files_only=args.local_embeddings)
    backends = tuple(args.backends or PILOT_BACKENDS)
    models = {}
    providers = {model: MeteredProbeProvider(client, profiles[model].pricing, budget,
                                             retry_reasoning="deepseek" not in model.casefold())
                 for model, client in clients.items()}
    try:
        for model, provider in providers.items():
            family = "deepseek" if "deepseek" in model.casefold() else model.rsplit("/", 1)[-1]
            other = next(
                (
                    name
                    for name in providers
                    if name != model
                    and ("deepseek" if "deepseek" in name.casefold() else name.rsplit("/", 1)[-1])
                    != family
                ),
                None,
            ) or next((name for name in providers if name != model), None)
            models[model] = run_model(
                output / model_output_name(model, tuple(providers)),
                task,
                provider,
                profiles[model].pricing,
                embedder,
                args.working_budget,
                backends,
                semantic_judge=(providers[other], profiles[other].pricing) if other else None,
            )
    finally:
        spend = budget.totals()
        write_json(output / "spend.json", spend)
        (output / "summary.md").write_text(format_report(models, spend, mode=args.task),
                                           encoding="utf-8")
    if any(row["errors"] for row in models.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
