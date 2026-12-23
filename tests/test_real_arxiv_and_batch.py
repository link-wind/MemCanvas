"""Tests for batch upsert, session-aware hints, provenance inspect, and real-arXiv verifier."""

from __future__ import annotations

from pathlib import Path

import pytest
from memcanvas import (
    CapsuleContract,
    ContractClaim,
    MemCanvasWorkspace,
    RevisionConflictError,
)
from memcanvas.domain.models import DocChunk, Document


def test_upsert_nodes_batch_atomic_and_fts_indexed(tmp_path: Path) -> None:
    with MemCanvasWorkspace(tmp_path / "batch.db") as ws:
        cvs = ws.canvas.create_canvas("human", "Batch Canvas", canvas_id="c_batch")
        saved, rev = ws.canvas.upsert_nodes_batch(
            "human",
            cvs.id,
            expected_rev=cvs.working_rev,
            nodes=[
                {
                    "node_id": "n1",
                    "kind": "evidence",
                    "title": "Alpha finding",
                    "content": "Supports recursive contracts.",
                    "source_ref": "arxiv_2607_23588#p1_c1",
                },
                {
                    "node_id": "n2",
                    "kind": "claim",
                    "title": "Beta synthesis",
                    "content": "Combines capsule DAG semantics.",
                },
            ],
        )
        assert len(saved) == 2
        assert rev == cvs.working_rev + 1
        hits = ws.store.search_working_nodes("recursive contracts", [cvs.id])
        assert any(n.id == "n1" for n, _ in hits)

        with pytest.raises(RevisionConflictError):
            ws.canvas.upsert_nodes_batch(
                "human",
                cvs.id,
                expected_rev=cvs.working_rev,
                nodes=[{"kind": "claim", "title": "Stale write"}],
            )


@pytest.mark.research
def test_session_aware_expansion_hints_and_source_ref_inspect(tmp_path: Path) -> None:
    from memcanvas_eval.backends import MemCanvasBackend
    from memcanvas_eval.runtime import TaskState
    with MemCanvasWorkspace(tmp_path / "prov.db") as ws:
        doc = Document(
            id="arxiv_2607_23588",
            title="JarvisHub",
            source_type="arxiv",
            page_count=15,
        )
        chunk = DocChunk(
            doc_id="arxiv_2607_23588",
            chunk_id="p1_c1",
            page_no=1,
            section="Abstract",
            text="JarvisHub models multimodal artifacts as typed canvas nodes and links.",
            token_count=12,
        )
        ws.store.save_document(doc, [chunk])

        src = ws.canvas.create_canvas("human", "Source", canvas_id="c_src")
        rev = src.working_rev
        _, rev = ws.canvas.upsert_node(
            "human",
            src.id,
            expected_rev=rev,
            node_id="ev1",
            kind="evidence",
            title="JarvisHub core",
            content="Canvas state + protocol bridge.",
            source_ref="arxiv_2607_23588#p1_c1",
        )
        _, rev = ws.canvas.upsert_node(
            "human",
            src.id,
            expected_rev=rev,
            node_id="ev_lim",
            kind="evidence",
            title="JarvisHub limit",
            content="No recursive versioned capsule contract.",
            source_ref="arxiv_2607_23588#p1_c1",
        )
        _, rev = ws.canvas.link_nodes(
            "human",
            src.id,
            expected_rev=rev,
            src_ref="c_src@HEAD:ev_lim",
            dst_ref="c_src@HEAD:ev1",
            relation="qualifies",
        )
        cap, _ = ws.composition.pack_canvas(
            "human",
            src.id,
            CapsuleContract(
                purpose="JarvisHub summary",
                key_claims=[ContractClaim(statement="Typed canvas", evidence_node_ids=["ev1"])],
                exported_node_ids=["ev1"],
            ),
            expected_rev=rev,
        )

        comp = ws.canvas.create_canvas("human", "Comp", canvas_id="c_comp")
        _, _ = ws.composition.import_capsule(
            "human", comp.id, cap.id, expected_rev=comp.working_rev
        )

        backend = MemCanvasBackend(ws)
        # Before expansion, Expansion Hints surface the undisclosed qualifier caveat.
        ctx1 = backend.compile_working_context(
            "human",
            TaskState(task_id="t1", canvas_id=comp.id, query="JarvisHub"),
            budget=500,
        )
        assert len(ctx1.expansion_hints) == 1
        assert ctx1.expansion_hints[0].capsule_id == cap.id

        # Once marked expanded in TaskState, the compiler stops nagging for the same capsule.
        ctx2 = backend.compile_working_context(
            "human",
            TaskState(
                task_id="t1",
                canvas_id=comp.id,
                query="JarvisHub",
                expanded_capsule_ids=[cap.id],
            ),
            budget=500,
        )
        assert ctx2.expansion_hints == []

        # 3rd-tier provenance drill-down via inspect(node_ref="doc_id#chunk_id")
        res = backend.execute_tool("human", "inspect", {"node_ref": "arxiv_2607_23588#p1_c1"})
        assert res.ok
        assert res.data["document_id"] == "arxiv_2607_23588"
        assert res.data["page_no"] == 1
        assert "typed canvas nodes" in res.data["text"]


@pytest.mark.research
def test_real_arxiv_verifier_scores_valid_and_hallucinated_refs() -> None:
    from memcanvas_eval.runtime import AgentRunResult, CostSummary
    pytest.importorskip("memcanvas_eval")
    from benchmarks.real_arxiv.build_and_eval import (
        RELATED_WORK_PAPERS,
        _verify_real_arxiv_synthesis,
    )

    assert len(RELATED_WORK_PAPERS) == 7
    valid_refs = {
        "arxiv_2310_08560#p1_c1",
        "arxiv_2607_23588#p1_c1",
        "arxiv_2607_23588#p3_c3",
    }
    fake_run = AgentRunResult(
        task_id="t_real",
        backend_name="memcanvas",
        agent_id="human",
        final_answer="",
        parsed_json={
            "comparisons": [
                {"paper": p["short_name"], "arxiv_id": p["arxiv_id"]}
                for p in RELATED_WORK_PAPERS
            ],
            "jarvishub_vs_memcanvas": (
                "JarvisHub lacks recursive versioned capsule contracts "
                "(arxiv_2607_23588#p1_c1, arxiv_2607_23588#p3_c3, arxiv_2310_08560#p1_c1, "
                "arxiv_2310_08560#p99_c9)."
            ),
        },
        steps_taken=3,
        terminated_reason="completed",
        cost=CostSummary(),
    )
    score = _verify_real_arxiv_synthesis(fake_run, valid_refs)
    assert score["covered_count"] == 7
    assert score["arxiv_id_recall"] == 1.0
    assert score["chunk_citations_total"] == 4
    assert score["chunk_citations_valid"] == 3
    assert score["chunk_citations_hallucinated"] == 1
    assert score["citation_grounding"] == 0.75
    assert score["jarvishub_distinction_ok"] is True
