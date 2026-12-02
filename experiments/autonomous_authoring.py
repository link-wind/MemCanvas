"""Author topic capsules in isolation and audit the immutable model-authored graph."""

from __future__ import annotations

from typing import Any

from memcanvas.backends import AblationPolicy, MemCanvasBackend
from memcanvas.domain.models import CanvasSnapshot, Capsule, CapsuleContract, NodeRef
from memcanvas.runtime import (
    AgentRunResult,
    AgentRuntime,
    LLMProvider,
    MemoryBackend,
    ModelPricing,
    TaskState,
    ToolResult,
    ToolSpec,
)
from memcanvas.workspace import MemCanvasWorkspace
from pydantic import BaseModel

from benchmarks.scicanvas.autonomous import AuthoringTopic, AutonomousTask

_AUTHOR = "author"
_BUILDER = "builder"
COMPOSER = "composer"
COMPOSITION_CANVAS = "composition"
_RISK_EDGES = frozenset({"contradicts", "qualifies", "supersedes"})
_AUTHOR_TOOLS = frozenset({"upsert_node", "link_nodes", "pack_canvas"})


class AuthoredTopic(BaseModel):
    snapshot: CanvasSnapshot
    capsule: Capsule | None
    run: AgentRunResult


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
        elif tool_name == "pack_canvas" and not self.workspace.store.list_working_nodes(
            self.topic.topic_id
        ):
            return ToolResult(ok=False, error={"message": "Build the topic graph before packing."})
        result = super().execute_tool(agent_id, tool_name, args)
        if tool_name == "pack_canvas" and result.ok:
            self.capsule = self.workspace.store.get_capsule(result.data["capsule_id"])
        return result.model_copy(update={"trace_id": None})


def runtime(backend: MemoryBackend, provider: LLMProvider, pricing: ModelPricing) -> AgentRuntime:
    return AgentRuntime(
        backend,
        provider,
        input_cost_per_1m=pricing.input_per_1m,
        output_cost_per_1m=pricing.output_per_1m,
        cache_read_cost_per_1m=pricing.cache_read_per_1m,
    )


def author_topic(
    topic: AuthoringTopic, provider: LLMProvider, pricing: ModelPricing
) -> AuthoredTopic:
    """Present only one topic's raw corpus and capture its first sealed contract."""
    documents = "\n\n".join(f"[{chunk.source_ref}]\n{chunk.text}" for chunk in topic.chunks)
    prompt = (
        f"Build a reusable scientific memory capsule for {topic.title} in {topic.topic_id}. "
        "The empty canvas starts at expected_rev=0. With upsert_node, write a batch of claims "
        "and evidence and assign your own short node_id and exact source_ref to each. Then use "
        "link_nodes with a batch of supported typed relations, using topic @HEAD node references. "
        "Orient qualifiers and supersessions from the limiting or replacing evidence to the "
        "affected claim. Use the returned revision for each subsequent write.\n"
        "Once the graph is ready, use pack_canvas with your own portable interface contract. "
        "Keep all contract prose together within about 120 words for future reuse. Write the "
        "most useful claims and caveats with their graph node references. After the pack call "
        'succeeds, return {"status":"packed"}.\n\n'
        f"SOURCE DOCUMENTS\n{documents}"
    )
    with MemCanvasWorkspace() as workspace:
        workspace.canvas.create_canvas(_AUTHOR, topic.title, canvas_id=topic.topic_id)
        backend = _AuthoringBackend(workspace, topic)
        run = runtime(backend, provider, pricing).run_task(
            agent_id=_AUTHOR,
            task_state=TaskState(
                task_id=topic.topic_id, canvas_id=topic.topic_id, query=topic.title
            ),
            task_prompt=prompt,
            working_budget=850,
            max_steps=6,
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
    task: AutonomousTask,
    authored: dict[str, AuthoredTopic],
    policy: AblationPolicy,
) -> dict[str, Capsule]:
    """Replay identical sealed graphs and contracts via real pack/import, varying one flag."""
    capsules: dict[str, Capsule] = {}
    for topic in task.topics:
        record = authored[topic.topic_id]
        if record.capsule is None:
            raise ValueError(f"Author did not pack {topic.topic_id}.")
        canvas = workspace.canvas.create_canvas(_BUILDER, topic.title, canvas_id=topic.topic_id)
        _, revision = workspace.canvas.upsert_nodes_batch(
            _BUILDER,
            canvas.id,
            expected_rev=canvas.working_rev,
            nodes=_node_entries(record.snapshot),
        )
        edges = _edge_entries(record.snapshot)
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
            record.capsule.contract,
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
    rescued_ids = (
        {NodeRef.parse(ref).node_id for ref in linted.system_caveat_refs} if linted else set()
    )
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
    return {
        "topic_id": topic.topic_id,
        "packed": contract is not None,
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
