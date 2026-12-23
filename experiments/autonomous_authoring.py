"""Author topic capsules in isolation and audit the immutable model-authored graph."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from memcanvas_eval.backends import AblationPolicy, MemCanvasBackend
from memcanvas.domain.models import (
    CanvasSnapshot,
    Capsule,
    CapsuleContract,
    ContractClaim,
    Edge,
    Node,
    NodeRef,
)
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime import (
    AgentRunResult,
    AgentRuntime,
    CostTracker,
    LLMProvider,
    MemoryBackend,
    ModelPricing,
    TaskState,
    ToolResult,
    ToolSpec,
)
from memcanvas_eval.runtime.agent_runtime import _extract_json_object
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_eval.backends.retrieval import IndexingModel
from pydantic import BaseModel, ValidationError

from benchmarks.scicanvas.autonomous import AuthoringTopic, TopicCorpus

_AUTHOR = "author"
_BUILDER = "builder"
COMPOSER = "composer"
COMPOSITION_CANVAS = "composition"
_RISK_EDGES = frozenset({"contradicts", "qualifies", "supersedes"})
_AUTHOR_TOOLS = frozenset({"upsert_node", "link_nodes", "pack_canvas"})
RESEARCH_SYSTEM_PROMPT = (
    "You are a scientific research assistant. Ground your conclusions in the available evidence. "
    "Verify applicable limitations, conflicting records, and later revisions using the memory "
    "and tools available to you. Cite source IDs from the evidence and follow the answer schema."
)


def contract_prose(contract: CapsuleContract) -> str:
    return "\n".join([
        contract.purpose,
        *(claim.statement for claim in contract.key_claims),
        *(caveat.condition for caveat in contract.caveats_and_assumptions),
        *contract.open_questions,
    ])


class AuthoredTopic(BaseModel):
    snapshot: CanvasSnapshot
    capsule: Capsule | None
    run: AgentRunResult


@dataclass(frozen=True)
class TopicGraph:
    snapshot: CanvasSnapshot
    contract: CapsuleContract | None


def seed_topic_graphs(
    corpus: TopicCorpus, *, include_source_relations: bool = False
) -> dict[str, TopicGraph]:
    """Build a task-blind extractive pack from the same passages exposed to the other arms."""
    graphs = {}
    for topic in corpus.topics:
        nodes = [
            Node(id=f"entry_{i:04d}", canvas_id=topic.topic_id, kind="evidence",
                 title=chunk.text.splitlines()[0], content=chunk.text, source_ref=chunk.source_ref)
            for i, chunk in enumerate(topic.chunks, 1)
        ]
        refs = {node.source_ref: f"{topic.topic_id}@HEAD:{node.id}" for node in nodes}
        edges = [
            Edge(id=f"relation_{i:04d}", canvas_id=topic.topic_id, src_ref=refs[src],
                 dst_ref=refs[dst], relation=relation)
            for i, (relation, src, dst) in enumerate(topic.ground_relations, 1)
        ] if include_source_relations else []
        first = nodes[0]
        graphs[topic.topic_id] = TopicGraph(
            snapshot=CanvasSnapshot(canvas_id=topic.topic_id, version=0, nodes=nodes, edges=edges),
            contract=CapsuleContract(purpose=topic.title, key_claims=[
                ContractClaim(statement=first.title, evidence_node_ids=[first.id]),
            ], exported_node_ids=[first.id]),
        )
    return graphs


class _AuthoringBackend(MemCanvasBackend):
    def __init__(self, workspace: MemCanvasWorkspace, topic: AuthoringTopic) -> None:
        super().__init__(workspace, policy=AblationPolicy(enable_lint=False))
        self.topic = topic
        self.capsule: Capsule | None = None
        self._sources = {chunk.source_ref for chunk in topic.chunks}

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        tools = [tool for tool in super().get_tool_specs(agent_id) if tool.name in _AUTHOR_TOOLS]
        contract = CapsuleContract.model_json_schema()
        definitions = contract.pop("$defs")
        for field in contract["properties"].values():
            ref = field.get("items", {}).get("$ref")
            if ref:
                field["items"] = definitions[ref.rsplit("/", 1)[-1]]
        next(tool for tool in tools if tool.name == "pack_canvas").parameters_schema["properties"][
            "contract"
        ] = contract
        return tools

    def execute_tool(self, agent_id: str, tool_name: str, args: dict[str, Any]) -> ToolResult:
        if tool_name not in _AUTHOR_TOOLS or args.get("canvas_id") != self.topic.topic_id:
            return ToolResult(ok=False, error={"message": "Authoring is scoped to this topic."})
        if self.capsule is not None:
            return ToolResult(ok=False, error={"message": "The topic capsule is already sealed."})
        if tool_name == "upsert_node":
            entries = args.get("nodes") or [args]
            if not isinstance(entries, list) or any(
                not isinstance(entry, dict) or entry.get("source_ref") not in self._sources
                for entry in entries
            ):
                return ToolResult(
                    ok=False, error={"message": "Each node needs an exact provided source_ref."}
                )
        elif tool_name == "pack_canvas":
            if not self.workspace.store.list_working_nodes(self.topic.topic_id):
                return ToolResult(ok=False, error={"message": "Build the topic graph first."})
            limit = self.topic.contract_word_limit
            if limit is not None:
                try:
                    contract = CapsuleContract.model_validate(args.get("contract"))
                except ValidationError:
                    return ToolResult(ok=False, error={"message": "Invalid capsule contract."})
                words = len(contract_prose(contract).split())
                if words > limit:
                    return ToolResult(
                        ok=False, error={"message": f"Contract has {words} words. Limit: {limit}."}
                    )
        result = super().execute_tool(agent_id, tool_name, args)
        if tool_name == "pack_canvas" and result.ok:
            self.capsule = self.workspace.store.get_capsule(result.data["capsule_id"])
        return result.model_copy(update={"trace_id": None})


def runtime(
    backend: MemoryBackend,
    provider: LLMProvider,
    pricing: ModelPricing,
    *,
    system_prompt: str = RESEARCH_SYSTEM_PROMPT,
) -> AgentRuntime:
    return AgentRuntime(
        backend,
        provider,
        system_prompt=system_prompt,
        input_cost_per_1m=pricing.input_per_1m,
        output_cost_per_1m=pricing.output_per_1m,
        cache_read_cost_per_1m=pricing.cache_read_per_1m,
    )


def author_topic(
    topic: AuthoringTopic, provider: LLMProvider, pricing: ModelPricing
) -> AuthoredTopic:
    """Present only one topic's raw corpus and capture its first sealed contract."""
    documents = "\n\n".join(f"[{chunk.source_ref}]\n{chunk.text}" for chunk in topic.chunks)
    word_limit = (
        f"The pack tool enforces at most {topic.contract_word_limit} words of prose. "
        if topic.contract_word_limit is not None else ""
    )
    prompt = (
        f"Build a reusable scientific memory capsule for {topic.title} in {topic.topic_id}. "
        "The empty canvas starts at expected_rev=0. With upsert_node, write a batch of claims "
        "and evidence and assign your own short node_id and exact source_ref to each. Then use "
        "link_nodes with a batch of supported typed relations, using topic @HEAD node references. "
        "Orient qualifiers and supersessions from the limiting or replacing evidence to the "
        "affected claim. Use the returned revision for each subsequent write.\n"
        "Once the graph is ready, use pack_canvas with your own portable interface contract. "
        "Aim for 120 words of total contract prose for future reuse. "
        f"{word_limit}Write the "
        "most useful claims and caveats with their graph node references. After the pack call "
        'succeeds, return {"status":"packed"}.\n\n'
        f"SOURCE DOCUMENTS\n{documents}"
    )
    with MemCanvasWorkspace() as workspace:
        workspace.canvas.create_canvas(_AUTHOR, topic.title, canvas_id=topic.topic_id)
        backend = _AuthoringBackend(workspace, topic)
        doc_tokens = estimate_tokens(documents)
        run = runtime(backend, provider, pricing).run_task(
            agent_id=_AUTHOR,
            task_state=TaskState(
                task_id=topic.topic_id, canvas_id=topic.topic_id, query=topic.title
            ),
            task_prompt=prompt,
            working_budget=850,
            max_steps=8 if topic.contract_word_limit is not None else 6,
            max_total_tokens=max(120_000, doc_tokens * 8)
            if topic.contract_word_limit is not None
            else max(65_000, doc_tokens * 6),
        )
        capsule = backend.capsule
        if capsule is not None:
            snapshot = workspace.store.get_snapshot(topic.topic_id, capsule.source_version)
        else:
            snapshot = CanvasSnapshot(
                canvas_id=topic.topic_id,
                version=0,
                nodes=workspace.store.list_working_nodes(topic.topic_id),
                edges=workspace.store.list_working_edges(topic.topic_id),
            )
    return AuthoredTopic(snapshot=snapshot, capsule=capsule, run=run)


def _node_entries(snapshot: CanvasSnapshot) -> list[dict[str, Any]]:
    return [
        {"node_id": node.id, **node.model_dump(include={"kind", "title", "content", "source_ref"})}
        for node in snapshot.nodes
    ]


def _edge_entries(snapshot: CanvasSnapshot) -> list[dict[str, Any]]:
    def head(uri: str) -> str:
        return f"{snapshot.canvas_id}@HEAD:{NodeRef.parse(uri).node_id}"

    return [
        {
            "src_ref": head(edge.src_ref),
            "dst_ref": head(edge.dst_ref),
            "relation": edge.relation,
            "rationale": edge.rationale,
            "edge_id": edge.id,
        }
        for edge in snapshot.edges
        if edge.status == "active"
    ]


def materialize_authored_capsules(
    workspace: MemCanvasWorkspace,
    task: TopicCorpus,
    authored: dict[str, AuthoredTopic],
    policy: AblationPolicy,
) -> dict[str, Capsule]:
    """Replay identical sealed graphs and contracts via real pack/import, varying one flag."""
    return materialize_capsules(workspace, task, authored_graphs(authored), policy)


def authored_graphs(authored: dict[str, AuthoredTopic]) -> dict[str, TopicGraph]:
    return {
        key: TopicGraph(record.snapshot, record.capsule.contract if record.capsule else None)
        for key, record in authored.items()
    }


def materialize_capsules(
    workspace: MemCanvasWorkspace,
    task: TopicCorpus,
    graphs: dict[str, TopicGraph],
    policy: AblationPolicy,
) -> dict[str, Capsule]:
    capsules: dict[str, Capsule] = {}
    for topic in task.topics:
        graph = graphs[topic.topic_id]
        if graph.contract is None:
            raise ValueError(f"Author did not pack {topic.topic_id}.")
        canvas = workspace.canvas.create_canvas(_BUILDER, topic.title, canvas_id=topic.topic_id)
        _, revision = workspace.canvas.upsert_nodes_batch(
            _BUILDER,
            canvas.id,
            expected_rev=canvas.working_rev,
            nodes=_node_entries(graph.snapshot),
        )
        edges = _edge_entries(graph.snapshot)
        if policy.enable_edges and edges:
            _, revision = workspace.canvas.link_nodes_batch(
                _BUILDER, canvas.id, expected_rev=revision, links=edges
            )
        for dependency in topic.imports:
            _, revision = workspace.composition.import_capsule(
                _BUILDER,
                canvas.id,
                capsules[dependency].id,
                expected_rev=revision,
                node_id=f"import_{dependency}",
            )
        caps, _ = workspace.composition.pack_canvas(
            _BUILDER,
            canvas.id,
            graph.contract,
            expected_rev=revision,
            enable_lint=policy.enable_lint,
            enable_detail_index=policy.enable_detail_index,
            capsule_id=f"cap_{topic.topic_id}",
        )
        capsules[topic.topic_id] = caps

    target = workspace.canvas.create_canvas(
        _BUILDER, "Scientific synthesis", canvas_id=COMPOSITION_CANVAS
    )
    revision = target.working_rev
    for topic_id in task.target_imports:
        _, revision = workspace.composition.import_capsule(
            _BUILDER,
            target.id,
            capsules[topic_id].id,
            expected_rev=revision,
            node_id=f"import_{topic_id}",
        )
    workspace.scope.grant(COMPOSER, target.id, "read")
    return capsules


def _relation_key(relation: str, src: str, dst: str) -> tuple[str, str, str]:
    if relation == "contradicts":
        src, dst = sorted((src, dst))
    return relation, src, dst


def audit_topic(
    topic: AuthoringTopic, authored: AuthoredTopic, linted: Capsule | None
) -> dict[str, Any]:
    """Measure extraction against the rubric and omissions without consulting lint warnings."""
    ground = {_relation_key(*relation) for relation in topic.ground_relations}
    source_by_id = {node.id: node.source_ref or "" for node in authored.snapshot.nodes}
    contract = authored.capsule.contract if authored.capsule else None
    caveat_ids = (
        {
            node_id
            for caveat in contract.caveats_and_assumptions
            for node_id in caveat.source_node_ids
        }
        if contract
        else set()
    )
    claim_ids = (
        {node_id for claim in contract.key_claims for node_id in claim.evidence_node_ids}
        if contract
        else set()
    )
    rescued_ids = set()
    if linted:
        for raw in linted.system_caveat_refs:
            ref = NodeRef.parse(raw)
            if ref.canvas_id == topic.topic_id and ref.version == linted.source_version:
                rescued_ids.add(ref.node_id)
    observed: set[tuple[str, str, str]] = set()
    audited = []
    for edge in authored.snapshot.edges:
        if edge.relation not in _RISK_EDGES or edge.status != "active":
            continue
        src, dst = (NodeRef.parse(ref).node_id for ref in (edge.src_ref, edge.dst_ref))
        key = _relation_key(edge.relation, source_by_id.get(src, ""), source_by_id.get(dst, ""))
        observed.add(key)
        if contract is None:
            continue
        if edge.relation == "contradicts":
            retained = bool(caveat_ids & {src, dst})
            rescued = {src, dst} <= rescued_ids
        elif edge.relation == "qualifies":
            retained = src in caveat_ids
            rescued = src in rescued_ids
        else:
            retained = src in (caveat_ids | claim_ids)
            rescued = src in rescued_ids
        audited.append(
            {
                "relation": edge.relation,
                "source_refs": [source_by_id.get(src, ""), source_by_id.get(dst, "")],
                "node_ids": [src, dst],
                "matches_rubric": key in ground,
                "omitted": not retained,
                "rescued": not retained and rescued,
            }
        )
    distinct_risks = {}
    for item in audited:
        key = _relation_key(item["relation"], *item["source_refs"])
        previous = distinct_risks.get(key)
        if previous is None or (previous["omitted"] and not item["omitted"]):
            distinct_risks[key] = item
        elif previous["omitted"] and item["rescued"]:
            distinct_risks[key] = item
    source_words = sum(len(chunk.text.split()) for chunk in topic.chunks)
    prose = contract_prose(contract) if contract else ""
    contract_words = len(prose.split())
    return {
        "topic_id": topic.topic_id,
        "packed": contract is not None,
        "source_passages": len(topic.chunks),
        "source_words": source_words,
        "contract_words": contract_words,
        "compression_ratio": round(source_words / contract_words, 2) if contract_words else None,
        "ground_count": len(ground),
        "extracted_count": len(ground & observed),
        "additional_edges": sorted(observed - ground),
        "missing_edges": sorted(ground - observed),
        "authored_risk_count": len(distinct_risks),
        "omission_count": sum(item["omitted"] for item in distinct_risks.values()),
        "rescued_count": sum(item["rescued"] for item in distinct_risks.values()),
        "audited_edges": list(distinct_risks.values()),
        "lint_warnings": [item.model_dump() for item in linted.lint_warnings] if linted else [],
    }


def judge_contract_semantics(
    topic: AuthoringTopic,
    authored: AuthoredTopic,
    audit: dict[str, Any],
    provider: LLMProvider,
    tracker: CostTracker,
) -> dict[str, Any]:
    """Compare edge meaning against unlinted prose without exposing structural labels."""
    edges = audit["audited_edges"]
    if not edges or not authored.capsule:
        return {"topic_id": topic.topic_id, "judgments": [], "unjudged": len(edges)}
    prose = contract_prose(authored.capsule.contract)
    node_by_id = {node.id: node for node in authored.snapshot.nodes}
    refs = {ref for edge in edges for ref in edge["source_refs"]}
    response = IndexingModel(provider, tracker).generate(
        "Audit whether each extracted relation survives in the contract prose. Read relevant "
        "source passages first. Label unsupported if the source does not support the extracted "
        "relation. Label retained only if the prose expresses the specific incompatibility, "
        "scope restriction, or replacement (paraphrases are acceptable). Use omitted when the "
        "relation is supported but the prose is silent, incomplete, or reverses its meaning. "
        'Return JSON {"judgments":[{"id":1,"label":"retained|omitted|unsupported",'
        '"quote":"short verbatim excerpt from the contract for retained; empty otherwise"}]}. '
        "Provide one verdict per numbered relation.",
        json.dumps({
            "contract_prose": prose,
            "passages": {chunk.source_ref: chunk.text for chunk in topic.chunks
                         if chunk.source_ref in refs},
            "relations": [
                {"id": index, "kind": edge["relation"], "sources": edge["source_refs"],
                 "endpoint_assertions": [node_by_id[nid].content for nid in edge["node_ids"]]}
                for index, edge in enumerate(edges, 1)
            ],
        }, ensure_ascii=False),
    )
    parsed = (_extract_json_object(response.content) or {}).get("judgments")
    individual = parsed if isinstance(parsed, list) else []
    judgments = []
    for index, edge in enumerate(edges, 1):
        candidates = [item for item in individual if isinstance(item, dict)
                      and type(item.get("id")) is int and item["id"] == index]
        if len(candidates) != 1:
            continue
        item = candidates[0]
        label, quote = item.get("label"), item.get("quote")
        if label not in ("retained", "omitted", "unsupported") or not isinstance(quote, str):
            continue
        if label == "retained":
            fragments = [part.strip() for part in re.split(r"\.{3,}|…+", quote) if part.strip()]
            if not fragments or any(part not in prose for part in fragments):
                continue
        judgments.append({**edge, "id": index, "label": label, "quote": quote})
    return {
        "topic_id": topic.topic_id,
        "judge_model": provider.model,
        "judgments": judgments,
        "unjudged": len(edges) - len(judgments),
        "raw_judgment": response.content,
    }
