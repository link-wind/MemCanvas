"""Exercise autonomous packing, paired replay, each ablation, and spend limits offline."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pytest
from memcanvas.backends import MemCanvasBackend
from memcanvas.domain.models import CapsuleContract
from memcanvas.runtime import LLMResponse, ModelPricing, TaskState, ToolCall
from memcanvas.workspace import MemCanvasWorkspace

from benchmarks.scicanvas.autonomous import (
    AuthoringTopic,
    AutonomousTask,
    build_four_hop_probe,
    chunk_paper,
)
from benchmarks.scicanvas.schema import TaskGroundTruth
from experiments.autonomous_authoring import (
    COMPOSER,
    COMPOSITION_CANVAS,
    audit_topic,
    author_topic,
    materialize_authored_capsules,
)
from experiments.probe_budget import MeteredProbeProvider, ProbeBudget, ProbeLimitReached
from experiments.run_autonomous import POLICIES, run_composition_arm


class _Provider:
    model = "offline-test"

    def __init__(self, replies: list[LLMResponse]):
        self.replies = iter(replies)
        self.requests = []

    def generate(self, messages, tools, *, temperature=0.0, max_output_tokens=None):
        self.requests.append((messages, tools))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _call(name: str, **args) -> LLMResponse:
    return LLMResponse(
        prompt_tokens=20,
        completion_tokens=10,
        tool_calls=[ToolCall(id=name, name=name, arguments=args)],
    )


@pytest.fixture
def authored_fixture():
    topic_id = "topic_1"
    chunks = tuple(
        chunk_paper(f"P-T1-{index:03d}", f"Report {index}", body)[0]
        for index, body in enumerate(
            ["Strong gain.", "Holding conditions.", "Chronorisk archived.", "Uncorrelated."], 1
        )
    )
    topic = AuthoringTopic(
        topic_id,
        "Instruments",
        chunks,
        ground_relations=(("qualifies", chunks[1].source_ref, chunks[0].source_ref),),
    )
    task = AutonomousTask(
        task_id="small",
        topics=(topic,),
        target_imports=(topic_id,),
        query="chronorisk",
        task_prompt="TARGET CANARY. Return the canonically selected method.",
        ground_truth=TaskGroundTruth(required_selections={"method": ["validated"]}),
    )
    contract = CapsuleContract(
        purpose="Portable measurements", exported_node_ids=["n0"]
    ).model_dump()
    model = _Provider(
        [
            _call(
                "upsert_node",
                canvas_id=topic_id,
                expected_rev=0,
                nodes=[
                    dict(
                        kind="evidence",
                        node_id=f"n{index}",
                        title=f"Entry {index}",
                        content=chunk.text,
                        source_ref=chunk.source_ref,
                    )
                    for index, chunk in enumerate(chunks)
                ],
            ),
            _call(
                "link_nodes",
                canvas_id=topic_id,
                expected_rev=1,
                edges=[
                    dict(
                        src_ref=f"{topic_id}@HEAD:n1",
                        dst_ref=f"{topic_id}@HEAD:n0",
                        relation="qualifies",
                    ),
                    dict(
                        src_ref=f"{topic_id}@HEAD:n3",
                        dst_ref=f"{topic_id}@HEAD:n2",
                        relation="supersedes",
                    ),
                ],
            ),
            _call("pack_canvas", canvas_id=topic_id, expected_rev=2, contract=contract),
            LLMResponse(content='{"status":"packed"}'),
        ]
    )
    record = author_topic(topic, model, ModelPricing())
    return task, topic, record, model


def test_autonomous_topic_uses_only_source_text_and_seals_one_model_authored_contract(
    authored_fixture, tmp_path: Path
):
    task, topic, record, author = authored_fixture
    assert record.capsule is not None
    assert record.snapshot.version == 1
    assert record.capsule.contract.purpose == "Portable measurements"
    assert not record.capsule.system_caveat_refs
    for messages, _ in author.requests:
        original = next(message.content for message in messages if message.role == "user")
        assert all(chunk.text in original for chunk in topic.chunks)
        assert "TARGET CANARY" not in original
        assert "validated" not in original

    with MemCanvasWorkspace() as workspace:
        caps = materialize_authored_capsules(
            workspace, task, {topic.topic_id: record}, POLICIES["memcanvas"]
        )
        audit = audit_topic(topic, record, caps[topic.topic_id])
        assert caps[topic.topic_id].contract == record.capsule.contract
        assert audit["extracted_count"] == 1
        assert audit["authored_risk_count"] == 2
        assert audit["omission_count"] == 2
        assert audit["rescued_count"] == 1
        assert workspace.scope.has_role(COMPOSER, COMPOSITION_CANVAS, "read")
        assert not workspace.scope.has_role(COMPOSER, topic.topic_id, "read")

    prompts = []
    for name in ("memcanvas", "without_linter", "long_context"):
        replies = [LLMResponse(content='{"method":"validated"}')]
        if name != "long_context":
            replies.insert(0, _call("inspect", capsule_id=f"cap_{topic.topic_id}", depth=1))
        composer = _Provider(replies)
        result = run_composition_arm(
            name,
            tmp_path,
            task,
            {topic.topic_id: record},
            composer,
            ModelPricing(),
            None,
            420,
        )
        assert result.score.task_success
        if name != "long_context":
            assert result.run.traces[0].tool_calls[0]["ok"]
            assert any(
                message.role == "tool" and topic.chunks[0].source_ref in message.content
                for message in composer.requests[1][0]
            )
        prompts.append(composer.requests[0][0][0].content)
    assert len(set(prompts)) == 1


def test_single_component_ablations_change_only_the_intended_behavior(authored_fixture):
    task, topic, record, _ = authored_fixture
    full = asdict(POLICIES["memcanvas"])
    fields = {
        "without_linter": "enable_lint",
        "without_hints": "enable_expansion_hints",
        "without_conflict_closure": "conflict_aware_expand",
        "without_hint_suppression": "enable_session_aware_hint_suppression",
        "without_typed_edges": "enable_edges",
    }
    for name, field in fields.items():
        assert asdict(POLICIES[name]) == {**full, field: False}

    for name, policy in POLICIES.items():
        with MemCanvasWorkspace() as workspace:
            caps = materialize_authored_capsules(workspace, task, {topic.topic_id: record}, policy)
            backend = MemCanvasBackend(workspace, policy=policy)
            cap = caps[topic.topic_id]
            assert cap.contract == record.capsule.contract
            state = TaskState(task_id="t", canvas_id=COMPOSITION_CANVAS, query="chronorisk")
            initial = backend.compile_working_context(COMPOSER, state, 800)
            already_seen = state.model_copy(update={"expanded_capsule_ids": [cap.id]})
            advanced = backend.compile_working_context(COMPOSER, already_seen, 800)
            if name in {"memcanvas", "without_hint_suppression"}:
                assert initial.expansion_hints
                assert bool(advanced.expansion_hints) == (name == "without_hint_suppression")
            if name == "without_hints":
                assert initial.expansion_hints == []
            if name in {"without_typed_edges", "without_linter"}:
                assert cap.system_caveat_refs == []
            expansion = backend.execute_tool(
                COMPOSER,
                "inspect",
                {
                    "capsule_id": cap.id,
                    "via_canvas_id": COMPOSITION_CANVAS,
                    "query": "chronorisk",
                },
            )
            assert expansion.ok
            revealed = {node["id"] for node in expansion.data["nodes"]}
            assert ("n3" in revealed) == (policy.conflict_aware_expand and policy.enable_edges)
            if name == "without_typed_edges":
                assert expansion.data["edges"] == []
                assert workspace.store.get_snapshot(topic.topic_id, cap.source_version).edges == []


def test_four_hop_probe_has_opaque_sources_and_chain():
    task = build_four_hop_probe()
    assert len(task.topics) == 4
    for parent, child in zip(task.topics, task.topics[1:], strict=False):
        assert child.imports == (parent.topic_id,)
    assert task.target_imports == (task.topics[-1].topic_id,)
    refs = {chunk.source_ref for chunk in task.chunks}
    assert len(refs) == len(task.chunks)
    assert all(ref.startswith("P-T") and "P-BG" not in ref for ref in refs)
    assert all(
        src in refs and dst in refs
        for topic in task.topics
        for _, src, dst in topic.ground_relations
    )


def test_probe_budget_persists_and_does_not_charge_disk_cache(tmp_path: Path):
    path = tmp_path / "usage.db"
    budget = ProbeBudget(path, 0.49, max_calls=2)
    raw = _Provider(
        [
            LLMResponse(prompt_tokens=100, completion_tokens=100),
            LLMResponse(prompt_tokens=100, completion_tokens=100, cached=True),
        ]
    )
    metered = MeteredProbeProvider(raw, ModelPricing(input_per_1m=1, output_per_1m=1), budget)
    metered.generate([], [])
    metered.generate([], [])
    restarted = ProbeBudget(path, 0.49, max_calls=2)
    totals = {row["status"]: row for row in restarted.totals()}
    assert totals["metered"]["usd"] == pytest.approx(0.0002)
    assert totals["cached"]["usd"] == 0
    with pytest.raises(ProbeLimitReached):
        restarted.reserve(raw.model, 0.49)
    restarted.reserve(raw.model, 0.01)
    with pytest.raises(ProbeLimitReached):
        restarted.reserve(raw.model, 0.01)


def test_probe_retries_a_reasoning_only_truncation_once_inside_the_budget(tmp_path: Path):
    budget = ProbeBudget(tmp_path / "usage.db", 0.49)
    raw = _Provider(
        [
            RuntimeError("LLM API HTTP 502: the whole output spent on reasoning"),
            LLMResponse(content="done", prompt_tokens=100, completion_tokens=100),
        ]
    )
    metered = MeteredProbeProvider(raw, ModelPricing(input_per_1m=1, output_per_1m=1), budget)
    assert metered.generate([], []).content == "done"
    totals = {row["status"]: row for row in budget.totals()}
    assert totals["reserved"]["calls"] == totals["metered"]["calls"] == 1
