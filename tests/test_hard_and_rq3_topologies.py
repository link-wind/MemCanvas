"""Offline acceptance tests for Checkpoint 2's hard tasks and refutation matrix."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from memcanvas import MemCanvasWorkspace
from memcanvas.domain.models import NodeRef
from memcanvas.engine.composition import CompositionEngine
from memcanvas_eval.runtime import AgentRunResult, CostSummary, LLMResponse

from benchmarks.scicanvas.hard_tasks import build_hard_tasks
from benchmarks.scicanvas.verifier import verify_answer
from experiments import run_hard_and_ablations as hard
from experiments import run_rq3_topologies as rq3
from experiments.autonomous_authoring import (
    RESEARCH_SYSTEM_PROMPT,
    materialize_capsules,
    seed_topic_graphs,
)
from experiments.run_autonomous import POLICIES

_TASKS = build_hard_tasks()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("The offline experiment must not resolve a live provider or load embeddings.")

    monkeypatch.setattr(hard, "_load_gateway", forbidden)
    monkeypatch.setattr(hard, "FastEmbedder", forbidden)
    monkeypatch.setattr(rq3, "_load_gateway", forbidden)


@pytest.mark.parametrize("size", [60, 72, 150])
def test_hard_corpus_uses_opaque_source_ids(size):
    tasks = build_hard_tasks(papers_per_task=size)
    assert len(tasks) == len({task.task_id for task in tasks}) == 12
    for task in tasks:
        ids = {chunk.doc_id for chunk in task.chunks}
        refs = {chunk.source_ref for chunk in task.chunks}
        gt = task.ground_truth
        assert len(task.chunks) == len(ids) == len(refs) == size
        assert all(re.fullmatch(r"P-[0-9A-F]{8}-[0-9]{4}", paper) for paper in ids)
        assert ids == set(gt.valid_citations)
        assert set(gt.required_citations) <= ids
        assert set(gt.critical_hidden_sources) <= set(gt.required_citations)
        for topic in task.topics:
            topic_refs = {chunk.source_ref for chunk in topic.chunks}
            assert topic.ground_relations
            for relation, source, target in topic.ground_relations:
                assert relation in {"qualifies", "contradicts", "supersedes"}
                assert source in topic_refs and target in topic_refs and source != target
                assert source.partition("#")[0] in gt.critical_hidden_sources


@pytest.mark.parametrize("size", [59, 151])
def test_hard_corpus_rejects_sizes_outside_bounds(size):
    with pytest.raises(ValueError, match="between 60 and 150"):
        build_hard_tasks(papers_per_task=size)


@pytest.mark.parametrize("task", _TASKS, ids=lambda task: task.task_id)
def test_hard_verifier_enforces_exact_selections_conflicts_and_citations(task):
    gt = task.ground_truth
    selections = {key: values[0] for key, values in gt.required_selections.items()}
    answer = {
        **selections,
        "detected_conflicts": [
            " ".join(group[0] for group in conflict.required_term_groups)
            for conflict in gt.expected_conflicts
        ],
        "supporting_citations": gt.required_citations,
        "rejected_or_refuted_citations": [],
    }

    def score(parsed):
        return verify_answer(
            task,
            AgentRunResult(
                task_id=task.task_id,
                backend_name="test",
                agent_id="test",
                final_answer=json.dumps(parsed),
                parsed_json=parsed,
                steps_taken=1,
                terminated_reason="final_answer",
                cost=CostSummary(),
            ),
        )

    assert gt.strict_selections and gt.minimum_citation_recall == 1
    assert score(answer).task_success
    field, canonical = next(iter(selections.items()))
    assert not score({**answer, field: f"{canonical} (recommended)"}).task_success
    assert not score({**answer, field: [canonical]}).task_success
    assert not score({**answer, "detected_conflicts": []}).task_success
    missing = score({**answer, "supporting_citations": gt.required_citations[1:]})
    assert not missing.task_success and missing.citation_recall < 1
    invalid = score({**answer, "rejected_or_refuted_citations": ["P-UNKNOWN-9999"]})
    assert not invalid.task_success
    assert invalid.details["invalid_citations"] == ["P-UNKNOWN-9999"]
    if gt.forbidden_negative_transfers:
        forbidden = score({**answer, field: gt.forbidden_negative_transfers[0]})
        assert not forbidden.task_success and forbidden.negative_transfer_rate > 0


@pytest.mark.parametrize("task", _TASKS, ids=lambda task: task.task_id)
def test_extractive_linter_rescues_hidden_boundary_sources(task):
    graphs = seed_topic_graphs(task, include_source_relations=True)
    with MemCanvasWorkspace() as full, MemCanvasWorkspace() as ablated:
        linted = materialize_capsules(full, task, graphs, POLICIES["memcanvas"])
        unlinted = materialize_capsules(ablated, task, graphs, POLICIES["without_linter"])
        recovered = set()
        for topic_id, graph in graphs.items():
            nodes = {node.id: node.source_ref for node in graph.snapshot.nodes}
            exports = linted[topic_id].contract.exported_node_ids
            assert exports == [graph.snapshot.nodes[0].id]
            assert linted[topic_id].contract == unlinted[topic_id].contract
            assert unlinted[topic_id].system_caveat_refs == []
            local_refs = {
                ref.node_id
                for uri in linted[topic_id].system_caveat_refs
                if (ref := NodeRef.parse(uri)).canvas_id == topic_id
            }
            for edge in graph.snapshot.edges:
                source, target = (
                    NodeRef.parse(uri).node_id for uri in (edge.src_ref, edge.dst_ref)
                )
                if source not in exports and (edge.relation != "supersedes" or target in exports):
                    assert source in local_refs
                    recovered.add(nodes[source].partition("#")[0])
        assert recovered
        assert recovered <= set(task.ground_truth.critical_hidden_sources)


def test_full_dryrun_uses_one_prompt_one_graph_input_and_resumes(tmp_path, monkeypatch):
    pytest.importorskip("umap", reason="RAPTOR clustering requires the research group")
    prompts = []
    graph_inputs = {}
    base = hard.run_hard_arm

    class RecordingProvider(hard.DryRunProvider):
        def generate(self, messages, tools, *, temperature=0.0):
            if "## Current Working Memory" in messages[1].content:
                prompts.append((messages[0].content, messages[2].content))
            return super().generate(messages, tools, temperature=temperature)

    def record(name, output, task, graphs, *args, **kwargs):
        graph_inputs[name] = graphs
        return base(name, output, task, graphs, *args, **kwargs)

    monkeypatch.setattr(hard, "DryRunProvider", RecordingProvider)
    monkeypatch.setattr(hard, "run_hard_arm", record)
    argv = [
        "--mode",
        "dryrun",
        "--preset",
        "full",
        "--models",
        "offline",
        "--task-limit",
        "1",
        "--papers-per-task",
        "72",
        "--output-dir",
        str(tmp_path),
    ]
    hard.main(argv)
    result_file = tmp_path / "results.json"
    payload = json.loads(result_file.read_text())
    rows = {row["backend"]: row["result"] for row in payload["rows"]}
    assert payload["errors"] == {}
    assert len(rows) == 12
    assert set(rows) == set(hard.PRESETS["full"])
    assert prompts and set(prompts) == {(RESEARCH_SYSTEM_PROMPT, _TASKS[0].task_prompt)}
    assert all(graph_inputs[name] is graph_inputs["memcanvas"] for name in hard.GRAPH_BACKENDS)
    assert all(result["run"]["cost"]["llm_calls"] > 0 for result in rows.values())
    assert rows["amem"]["index_details"]["compact_neighbors"] is True
    assert rows["amem"]["index_details"]["note_count"] == 72
    assert rows["amem"]["indexing"]["llm_calls"] == 2 * 72 - 1
    assert "单组件消融" in (tmp_path / "summary.md").read_text()
    assert json.loads((tmp_path / "spend.json").read_text()) == []

    prompts.clear()
    graph_inputs.clear()
    hard.main(argv)
    assert not prompts and not graph_inputs
    assert json.loads(result_file.read_text()) == payload


def test_autonomous_authoring_is_cached_for_later_arms(tmp_path, monkeypatch):
    task = _TASKS[0]
    kwargs = [
        "--graph-mode",
        "autonomous",
        "--models",
        "offline",
        "--task-ids",
        task.task_id,
        "--seed",
        "9",
        "--max-steps",
        "2",
        "--output-dir",
        str(tmp_path),
    ]
    hard.main([*kwargs, "--backends", "memcanvas"])
    checkpoints = list(Path(tmp_path).glob("checkpoints/**/authors/*.json"))
    assert len(checkpoints) == len(task.topics)
    authors = [json.loads(path.read_text()) for path in checkpoints]
    assert all(record["capsule"] and record["run"]["cost"]["tool_calls"] == 2 for record in authors)

    def author_again(*_args, **_kwargs):
        pytest.fail("A new arm must reuse the topic authoring checkpoints.")

    monkeypatch.setattr(hard, "author_topic", author_again)
    hard.main([*kwargs, "--preset", "ablations"])
    rows = json.loads((tmp_path / "results.json").read_text())["rows"]
    author_cost = {row["result"]["authoring_tokens"] for row in rows}
    assert len(rows) == 6 and len(author_cost) == 1 and next(iter(author_cost)) > 0


def test_all_rq3_topologies_dryrun_exact_match_and_resume(tmp_path, monkeypatch):
    original = CompositionEngine.trace_impact
    trace_calls = []

    def trace(self, source_canvas_id, **kwargs):
        result = original(self, source_canvas_id, **kwargs)
        trace_calls.append((source_canvas_id, kwargs.get("only_stale_against_version"), result))
        return result

    monkeypatch.setattr(CompositionEngine, "trace_impact", trace)
    argv = ["--mode", "dryrun", "--models", "offline", "--output-dir", str(tmp_path)]
    rq3.main(argv)
    payload = json.loads((tmp_path / "results.json").read_text())
    by_method = {
        method: {r["topology"]: r for r in payload["rows"] if r["method"] == method}
        for method in rq3.METHODS
    }
    scoped, flat = (by_method[method] for method in rq3.METHODS)
    assert len(scoped) == len(flat) == 12
    assert len(trace_calls) == 14
    for topology in rq3.TOPOLOGIES:
        result = scoped[topology.name]
        assert result["exact_scope_match"] is result["consistency_pass"] is True
        assert flat[topology.name]["consistency_pass"] is True
        for wave, fixture in zip(result["waves"], topology.waves, strict=True):
            order = wave["actual_order"]
            assert order == list(fixture.expected_order)
            position = {node: index for index, node in enumerate(order)}
            assert len(position) == len(order)
            assert all(
                position[source] < position[target]
                for source, target in topology.edges
                if source in position and target in position
            )
        assert result["total_llm_calls"] == 2 * sum(
            len(wave["actual_order"]) for wave in result["waves"]
        )
        assert result["total_tool_calls"] >= result["total_llm_calls"] // 2
    for key in (
        "irrelevant_isolated_update",
        "irrelevant_draft_unpacked",
        "version_already_current_noop",
    ):
        assert scoped[key]["actual_wake_set"] == []
        assert scoped[key]["total_llm_calls"] == scoped[key]["total_tokens"] == 0
        assert flat[key]["actual_wake_set"]

    versions = scoped["multi_version_v1_v2_v3_upgrade"]["waves"]
    assert [wave["published_version"] for wave in versions] == [2, 3]
    assert [wave["actual_order"] for wave in versions] == [["B", "B2"], ["B", "B2", "C", "C2"]]
    assert ["B", "A", 1] in versions[0]["imports_before"]
    assert ["C", "A", 2] in versions[0]["imports_before"]
    assert ["B", "A", 2] in versions[0]["imports_after"]
    assert ["B", "A", 3] in versions[1]["imports_after"]
    assert ["C", "A", 3] in versions[1]["imports_after"]
    assert ("A", 2, []) in trace_calls
    assert ("X", None, []) in trace_calls
    assert flat["multi_version_v1_v2_v3_upgrade"]["waves"][0]["actual_order"] == [
        "B",
        "B2",
        "C",
        "C2",
    ]

    sums = payload["aggregate"]["offline"]
    assert sums["memcanvas_scoped"]["redundant_worker_invocations"] == 0
    for metric in ("redundant_worker_invocations", "total_tokens"):
        assert sums["memcanvas_scoped"][metric] < sums["flat_broadcast"][metric]
    assert json.loads((tmp_path / "spend.json").read_text()) == []
    assert (tmp_path / "summary.md").exists()

    trace_calls.clear()
    rq3.main(argv)
    assert not trace_calls
    assert json.loads((tmp_path / "results.json").read_text()) == payload


def test_rq3_consistency_checks_review_output():
    class WrongAnswer:
        model = "wrong"

        def generate(self, *_args, **_kwargs):
            return LLMResponse(content='{"module":"R","findings":{}}')

    result = rq3.run_topology(rq3.TOPOLOGIES[0], "memcanvas_scoped", provider=WrongAnswer())
    assert result["exact_scope_match"] is True
    assert result["consistency_pass"] is False
