"""Offline checks for full-stuffing, semantic retrieval, recursive RAPTOR, and A-Mem."""

from __future__ import annotations

import json
import random
from collections.abc import Sequence

import pytest
from memcanvas.domain.models import DocChunk
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime import AgentRuntime, CostTracker, LLMResponse, TaskState, ToolCall
from memcanvas_eval.backends import AMemBackend, DenseRAGBackend, LongContextBackend, RAPTORBackend
from pydantic import ValidationError

from benchmarks.scicanvas.autonomous import chunk_paper

STATE = TaskState(task_id="test", canvas_id="eval", query="particle")


class _Embeddings:
    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]:
        return [(1.0, 0.0) if "particle" in text else (0.0, 1.0) for text in texts]


class _ScriptedModel:
    model = "offline-test"

    def __init__(self, replies: list[str | LLMResponse]) -> None:
        self.replies = iter(replies)
        self.requests = []

    def generate(self, messages, tools, *, temperature=0.0):
        self.requests.append((messages, tools))
        reply = next(self.replies)
        if isinstance(reply, LLMResponse):
            return reply
        return LLMResponse(content=reply, prompt_tokens=10, completion_tokens=5)


def test_long_context_stuffs_all_passages_without_retrieval_or_silent_truncation():
    chunks = chunk_paper("P-T1-001", "Particle observations", "A measurement. " * 400)
    assert len(chunks) > 1
    assert all(len(chunk.text.split("\n", 1)[1]) <= 960 for chunk in chunks)
    model = _ScriptedModel(['{"answer":"ok"}'])
    backend = LongContextBackend(chunks, max_context_tokens=8_000)
    result = AgentRuntime(backend, model).run_task(
        agent_id="test", task_state=STATE, task_prompt="Analyze", working_budget=2
    )
    messages, tools = model.requests[0]
    assert tools == [] and result.cost.tool_calls == 0
    assert all(chunk.source_ref in messages[1].content for chunk in chunks)
    assert result.cost.context_tokens > 2
    with pytest.raises(ValueError, match="full-stuffing limit"):
        LongContextBackend(chunks, max_context_tokens=2)


def test_dense_rag_ranks_chunks_by_cosine_and_supports_budgeted_queries():
    chunks = [
        *chunk_paper("P-T1-001", "Detector", "Evidence about radiation."),
        *chunk_paper("P-T1-002", "Samples", "The particle measurements had low variance."),
    ]
    backend = DenseRAGBackend(chunks, embedder=_Embeddings(), top_k=1)
    context = backend.compile_working_context("test", STATE, 100)
    assert context.included_refs == [chunks[1].source_ref]
    assert "radiation" not in context.text
    result = backend.execute_tool("test", "search_memory", {"query": "radiation", "budget": 80})
    assert result.ok and result.data["refs"] == [chunks[0].source_ref]
    tiny = backend.compile_working_context("test", STATE, 2)
    assert tiny.included_refs == [] and tiny.omitted_refs == [chunks[1].source_ref]
    assert estimate_tokens(context.text) <= 100


def test_raptor_real_clustering_builds_a_recursive_index_and_retrieves_mixed_levels():
    pytest.importorskip("umap", reason="RAPTOR clustering requires the research group")
    class ClusterEmbeddings:
        def embed(self, texts, *, query=False):
            vectors = []
            for text in texts:
                group = 0 if "particle" in text else 1
                rng = random.Random(text)
                vector = [rng.random() * 0.04 for _ in range(12)]
                vector[group] += 1.0
                vectors.append(tuple(vector))
            return vectors

    chunks = [
        DocChunk(
            doc_id=f"P-T1-{index:03}",
            chunk_id="c1",
            text=(
                f"Test {index} of {'particle' if index % 2 else 'climate'} measurements. "
                "The instrument produced a record for comparison."
            ),
        )
        for index in range(26)
    ]
    model = _ScriptedModel(["particle summary with evidence"] * 100)
    tracker = CostTracker()
    tree = RAPTORBackend(
        chunks,
        provider=model,
        embedder=ClusterEmbeddings(),
        tracker=tracker,
        top_k=64,
        max_cluster_tokens=125,
    )
    assert len(tree.layers) >= 3
    assert tracker.summary.llm_calls == sum(len(level) for level in tree.layers[1:])
    assert all(
        len(parent) < len(child)
        for child, parent in zip(tree.layers, tree.layers[1:], strict=False)
    )
    assert any("[raptor:1:" in request[0][1].content for request in model.requests)
    context = tree.compile_working_context("test", STATE, 2500)
    assert any(ref.startswith("P-") for ref in context.included_refs)
    assert any(ref.startswith("raptor:2:") for ref in context.included_refs)
    parent = tree.layers[2][0]
    children = tree.passages[parent].links
    inspection = tree.execute_tool("test", "inspect", {"node_ref": parent})
    assert set(children) <= set(inspection.data["refs"])


def test_amem_constructs_links_evolves_and_reembeds_older_notes():
    first, second = (
        chunk_paper("P-T1-001", "Instrument A", "The field sensor stayed on.")[0],
        chunk_paper("P-T1-002", "Instrument B", "A new particle sensor was installed.")[0],
    )
    old = {"context": "initial result", "tags": ["sensor"], "keywords": ["uptime"]}
    new = {"context": "comparison", "tags": ["sensor"], "keywords": ["installation"]}
    evolution = {
        "links": [first.source_ref, "unknown"],
        "updates": [
            dict(
                ref=first.source_ref,
                context="particle comparator",
                tags=["baseline"],
                keywords=["comparison"],
            )
        ],
    }
    model = _ScriptedModel(
        [json.dumps(old), json.dumps(new), json.dumps(evolution), "wrong", "bad"]
    )
    tracker = CostTracker()
    memory = AMemBackend([first], provider=model, embedder=_Embeddings(), tracker=tracker)
    assert memory.vectors[first.source_ref] == (0.0, 1.0)
    memory.add_chunk(second)
    assert memory.vectors[first.source_ref] == (1.0, 0.0)
    assert memory.attributes[first.source_ref].tags == ["baseline"]
    assert memory.evolution_count == 1
    assert memory.passages[first.source_ref].links == (second.source_ref,)
    assert memory.passages[second.source_ref].links == (first.source_ref,)
    assert first.text in memory.passages[first.source_ref].text
    assert tracker.summary.llm_calls == 3
    assert tracker.summary.total_llm_tokens == 45
    with pytest.raises(ValidationError):
        memory.add_chunk(chunk_paper("P-T1-003", "Bad response", "Another observation.")[0])
    assert len(memory.passages) == 2


def test_amem_recovers_a_truncated_evolution_with_a_structured_tool_call():
    first, second = [
        chunk_paper(f"P-T1-{n:03d}", "Test", "particle observations")[0] for n in (1, 2)
    ]
    attributes = dict(context="description", keywords=["particle"], tags=["test"])
    changes = dict(
        links=[first.source_ref],
        updates=[
            dict(ref=first.source_ref, context="updated", keywords=["particle"], tags=["baseline"])
        ],
    )
    model = _ScriptedModel(
        [
            json.dumps(attributes),
            json.dumps(attributes),
            '{"links": [',
            LLMResponse(
                tool_calls=[ToolCall(id="submit", name="submit_memory_record", arguments=changes)]
            ),
        ]
    )
    memory = AMemBackend([first, second], provider=model, embedder=_Embeddings())
    assert memory.attributes[first.source_ref].context == "updated"
    assert memory.passages[second.source_ref].links == (first.source_ref,)
    assert model.requests[-1][1][0].name == "submit_memory_record"


@pytest.mark.parametrize("tool_fallback", [False, True])
def test_amem_skips_bad_updates_and_keeps_valid_changes(caplog, tool_fallback):
    first, second = (
        chunk_paper("P-1", "Previously observed", "Original particle reading.")[0],
        chunk_paper("P-2", "New observation", "Later particle reading.")[0],
    )
    attrs = {"context": "original", "keywords": ["particle"], "tags": ["sensor"]}
    valid = {**attrs, "ref": first.source_ref, "context": "updated"}
    evolution = {"links": [first.source_ref], "updates": [attrs, None, valid]}
    if tool_fallback:
        evolve = ["{}", LLMResponse(tool_calls=[ToolCall(
            id="changes", name="submit_memory_record", arguments=evolution
        )])]
    else:
        evolve = [json.dumps(evolution)]
    provider = _ScriptedModel([json.dumps(attrs), json.dumps(attrs), *evolve])
    backend = AMemBackend((first, second), provider=provider, embedder=_Embeddings())
    assert backend.attributes[first.source_ref].context == "updated"
    assert backend.evolution_count == 1
    assert backend.passages[second.source_ref].links == (first.source_ref,)
    assert "Skipping invalid A-Mem updates[0] (ref)" in caplog.text
    assert "Skipping invalid A-Mem updates[1]" in caplog.text
