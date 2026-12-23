"""Exercise budget and depth cuts through the real capsule and tool loop."""

from __future__ import annotations

import pytest
from memcanvas.domain.models import CapsuleContract
from memcanvas.engine.composition import _node_text_tokens
from memcanvas.workspace import MemCanvasWorkspace


def _capsule(workspace, name, child=None, body="Tracechain evidence from experiments."):
    canvas = workspace.canvas.create_canvas("owner", name, canvas_id=name)
    _, revision = workspace.canvas.upsert_node(
        "owner", canvas.id, expected_rev=0, kind="evidence",
        title="Tracechain evidence", content=body, node_id="evidence",
    )
    if child:
        _, revision = workspace.composition.import_capsule(
            "owner", canvas.id, child.id, expected_rev=revision, node_id="dependency",
        )
    capsule, _ = workspace.composition.pack_canvas(
        "owner", canvas.id, CapsuleContract(purpose="Tracechain observations"),
        expected_rev=revision, capsule_id=f"cap_{name}",
    )
    return capsule


@pytest.fixture
def chain():
    with MemCanvasWorkspace() as workspace:
        leaf = _capsule(workspace, "leaf")
        second = _capsule(workspace, "second", leaf)
        third = _capsule(workspace, "third", second)
        fourth = _capsule(workspace, "fourth", third)
        shallow = _capsule(workspace, "shallow")
        root = workspace.canvas.create_canvas("owner", "Root", canvas_id="root")
        rev = 0
        for capsule in (fourth, shallow):
            _, rev = workspace.composition.import_capsule(
                "owner", root.id, capsule.id, expected_rev=rev,
                node_id=f"import_{capsule.id}",
            )
        workspace.scope.grant("reader", root.id, "read")
        yield workspace, leaf, second, third, fourth, shallow


@pytest.mark.research
def test_depth_cut_reports_immediate_unexpanded_child_and_full_expansion_clears_it(chain):
    from memcanvas_eval.backends import MemCanvasBackend
    workspace, leaf, second, third, fourth, _ = chain
    backend = MemCanvasBackend(workspace)
    result = backend.execute_tool(
        "reader", "inspect", {"capsule_id": fourth.id, "depth": 2, "budget": 2000}
    )
    assert result.ok
    assert result.data["visited_capsules"] == [fourth.id, third.id]
    assert result.data["unexpanded_nested_capsule_ids"] == [second.id]
    assert leaf.id not in result.data["unexpanded_nested_capsule_ids"]
    complete = workspace.composition.expand_capsule(
        "reader", fourth.id, max_depth=4, token_budget=2000
    )
    assert complete.depth_reached == 4
    assert complete.unexpanded_nested_capsule_ids == []
    assert complete.visited_capsules == [fourth.id, third.id, second.id, leaf.id]


def test_budget_before_child_summary_or_child_content_reports_the_same_frontier(chain):
    workspace, _, _, third, fourth, _ = chain
    snapshot = workspace.store.get_snapshot(fourth.source_canvas_id, fourth.source_version)
    nested = next(node for node in snapshot.nodes if node.kind == "capsule")
    nested_cost = _node_text_tokens(nested)
    # The last case leaves some tokens after the import summary, too few for a child node.
    for budget in (1, nested_cost, nested_cost + 1):
        result = workspace.composition.expand_capsule(
            "reader", fourth.id, max_depth=4, token_budget=budget
        )
        assert result.visited_capsules == [fourth.id]
        assert result.depth_reached == 1
        assert result.unexpanded_nested_capsule_ids == [third.id]
        assert result.estimated_tokens <= budget


@pytest.mark.research
def test_agent_follows_four_hop_frontier_and_retires_completed_hints(chain):
    from memcanvas_eval.backends import MemCanvasBackend
    from memcanvas_eval.runtime import AgentRuntime, LLMResponse, TaskState, ToolCall
    workspace, leaf, second, _, fourth, shallow = chain

    class Scripted:
        model = "offline"

        def __init__(self):
            self.frames = []
            self.calls = iter([(fourth.id, 2), (second.id, 1), (leaf.id, 1), (shallow.id, 1)])

        def generate(self, messages, tools, *, temperature=0):
            self.frames.append(messages[1].content)
            action = next(self.calls, None)
            if action is None:
                return LLMResponse(content='{"ok":true}')
            cid, depth = action
            return LLMResponse(tool_calls=[ToolCall(
                id=cid, name="inspect", arguments={
                    "capsule_id": cid, "query": "tracechain", "depth": depth, "budget": 2000,
                },
            )])

    model = Scripted()
    result = AgentRuntime(MemCanvasBackend(workspace), model).run_task(
        agent_id="reader",
        task_state=TaskState(task_id="chain", canvas_id="root", query="tracechain"),
        task_prompt="Find the earliest evidence.", working_budget=650, max_steps=8,
    )
    frames = [frame.partition("## Expansion Hints")[2] for frame in model.frames]
    assert f"Capsule {fourth.id}" in frames[0]
    assert f"Capsule {second.id}: unexpanded nested capsule" in frames[1]
    assert f"Capsule {leaf.id}: unexpanded nested capsule" in frames[2]
    assert second.id not in frames[2]
    assert fourth.id not in frames[3] and leaf.id not in frames[3]
    assert f"Capsule {shallow.id}" in frames[3]
    assert not frames[4]
    assert result.terminated_reason == "completed"
    assert all(step.tool_calls[0]["ok"] for step in result.traces[:4])


@pytest.mark.research
def test_oversized_preview_is_budgeted_and_points_to_the_immutable_full_node():
    from memcanvas_eval.backends import MemCanvasBackend
    body = "Tracechain measurement. " + ("实验记录 evidence " * 600)
    with MemCanvasWorkspace() as workspace:
        capsule = _capsule(workspace, "source", body=body)
        backend = MemCanvasBackend(workspace)
        ref = "source@v1:evidence"
        budget = 100
        response = backend.execute_tool("owner", "inspect", {
            "capsule_id": capsule.id, "query": "tracechain", "budget": budget,
        })
        (preview,) = response.data["nodes"]
        assert preview["content"].startswith("Tracechain measurement.")
        assert f"inspect(node_ref='{ref}')" in preview["content"]
        assert response.data["estimated_tokens"] <= budget
        assert response.data["unexpanded_nested_capsule_ids"] == []
        assert backend.execute_tool("owner", "inspect", {"node_ref": ref}).data["node"][
            "content"
        ] == body
        tiny = backend.execute_tool("owner", "inspect", {
            "capsule_id": capsule.id, "query": "tracechain", "budget": 1,
        })
        assert any(ref in warning for warning in tiny.data["warnings"])
