"""Tests for PDF/Markdown corpus ingestion, provenance resolution, RQ2 10-capsule, and RQ3."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas import MemCanvasWorkspace
from memcanvas_server import create_app
from memcanvas_server.ingestion import ingest_markdown_text, normalize_arxiv_id


def test_corpus_ingestion_search_and_provenance_endpoints(tmp_path: Path) -> None:
    assert normalize_arxiv_id("https://arxiv.org/abs/2502.12110v2") == "2502.12110v2"
    assert normalize_arxiv_id("2401.18059") == "2401.18059"

    app = create_app(tmp_path / "ws_corpus", auto_seed_demo=True)
    with TestClient(app) as client:
        # Demo seeds provenance documents for P-ALG-3#sec5.2!
        resolved = client.get("/api/corpus/resolve", params={"source_ref": "P-ALG-3#sec5.2"})
        assert resolved.status_code == 200
        payload = resolved.json()
        assert payload["document"]["id"] == "P-ALG-3"
        assert "64GB" in payload["target_chunk"]["text"]

        # Upload a Markdown paper via multipart upload endpoint and search it via FTS5.
        md_bytes = (
            b"# Recursive Memory Contracts\n\n"
            b"## 3. Method\n"
            b"Capsule contracts expose explicit hard constraints and detail_index triggers.\n"
        )
        up = client.post(
            "/api/corpus/upload",
            files={"file": ("recursive_contracts.md", md_bytes, "text/markdown")},
        )
        assert up.status_code == 200
        doc_id = up.json()["document"]["id"]

        hits = client.post("/api/corpus/search", json={"query": "detail_index constraints"}).json()
        assert any(h["document"]["id"] == doc_id for h in hits["hits"])

        # Direct helper test
        store = app.state.memcanvas.workspace.store
        doc, chunks = ingest_markdown_text(
            store, tmp_path / "ws_corpus" / "corpus", title="Extra Note", text="Quantum graph note."
        )
        assert doc.id.startswith("doc_")
        assert len(chunks) == 1


def test_hybrid_search_ranks_with_an_injected_embedder(tmp_path: Path) -> None:
    class LocalEmbedder:
        def embed(self, texts):
            return [(1.0, 0.0) if "other" not in text else (0.0, 1.0) for text in texts]

    app = create_app(tmp_path / "ws", auto_seed_demo=False)
    with TestClient(app) as client:
        state = app.state.memcanvas
        for title in ("primary", "other"):
            ingest_markdown_text(
                state.workspace.store, tmp_path / "corpus", title=title, text=f"needle {title}"
            )
        state._hybrid_embedder = LocalEmbedder()
        result = client.post("/api/corpus/search", json={"query": "needle", "mode": "hybrid"})
        assert result.status_code == 200
        assert result.json()["mode"] == "hybrid_rrf"
        assert len(result.json()["hits"]) == 2


@pytest.mark.research
def test_rq2_ten_capsule_selective_expansion_hints(tmp_path: Path) -> None:
    from memcanvas_eval.backends import MemCanvasBackend
    from memcanvas_eval.runtime import TaskState
    pytest.importorskip("memcanvas_eval")
    from benchmarks.scicanvas import build_multi_capsule_tasks, materialize_task

    tasks = build_multi_capsule_tasks(total_capsules=10, seed=101)
    assert len(tasks) == 2
    t1 = tasks[0]
    assert len(t1.topics) == 10
    assert len(t1.target_imports) == 10
    total_papers = sum(len(t.nodes) for t in t1.topics)
    assert total_papers >= 100

    with MemCanvasWorkspace(tmp_path / "mc_10cap.db") as ws:
        mc = MemCanvasBackend(ws)
        materialize_task(t1, mc)
        ctx = mc.compile_working_context(
            "researcher",
            TaskState(
                task_id=t1.task_id, canvas_id=t1.target_canvas_id, query=t1.composition_query
            ),
            budget=750,
        )
        # Only a small subset of the 10 mounted capsules should trigger Expansion Hints!
        assert 2 <= len(ctx.expansion_hints) <= 4


@pytest.mark.research
def test_rq3_multi_agent_refutation_dryrun() -> None:
    pytest.importorskip("memcanvas_eval")
    from experiments.run_rq3_collab import run_rq3_experiment

    results = run_rq3_experiment(mode="dryrun")
    assert len(results) == 2
    by_method = {r.method: r for r in results}
    scoped = by_method["memcanvas_scoped"]
    flat = by_method["flat_broadcast"]

    assert scoped.consistency_pass is True
    assert flat.consistency_pass is True
    assert scoped.redundant_worker_invocations == 0
    assert flat.redundant_worker_invocations == 2
    assert scoped.total_tokens < flat.total_tokens
