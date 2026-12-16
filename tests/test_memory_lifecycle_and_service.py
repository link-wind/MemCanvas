"""Integration tests for outbox, WS since_seq replay, REST/MCP parity, and memory lifecycle."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.errors import RevisionConflictError
from memcanvas.domain.models import (
    Attachment,
    CapsuleContract,
    ContractAssumption,
    ContractConstraint,
    EventRecord,
)
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app


def test_transactional_outbox_emits_zero_events_on_rollback() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "Tx Test", canvas_id="tx")
        observed: list[EventRecord] = []
        ws.store.subscribe_events(observed.append)
        before_seq = ws.store.latest_event_seq()

        # Revision conflict inside transaction must roll back both state AND events
        with pytest.raises(RevisionConflictError):
            ws.canvas.upsert_node(
                "a1", "tx", expected_rev=99, node_id="n_bad", kind="module", title="Should Fail"
            )
        assert observed == []
        assert ws.store.latest_event_seq() == before_seq

        # Explicit mid-transaction exception after append_event must also roll back event
        with pytest.raises(RuntimeError, match="boom"):
            with ws.store.transaction():
                ws.store.append_event(
                    EventRecord(
                        event_type="synthetic.should_rollback",
                        actor_id="a1",
                        canvas_id="tx",
                    )
                )
                raise RuntimeError("boom")
        assert observed == []
        assert ws.store.latest_event_seq() == before_seq

        # Successful mutation emits atomically after commit
        _, rev = ws.canvas.upsert_node(
            "a1", "tx", expected_rev=0, node_id="n_ok", kind="module", title="Committed"
        )
        assert rev == 1
        assert len(observed) == 1
        assert observed[0].event_type == "canvas.node_upserted"
        assert ws.store.latest_event_seq() == observed[0].seq


def test_memory_proposal_dedup_supersedes_isolation_and_atomic_review(tmp_path: Path) -> None:
    code_file = tmp_path / "db.py"
    code_file.write_text("WAL = True\n", encoding="utf-8")

    with MemCanvasWorkspace(tmp_path / "memcanvas.db") as ws:
        ws.canvas.create_canvas("a1", "Backend", canvas_id="be")
        _, rev = ws.canvas.upsert_node(
            "a1",
            "be",
            expected_rev=0,
            node_id="n_auth",
            kind="decision",
            title="JWT Session Auth",
            content="Use short-lived JWT access tokens signed with RS256.",
            attachments=[
                Attachment(
                    type="code_ref",
                    title="db.py",
                    uri="db.py",
                    sha256="0" * 64,  # intentionally drifted fingerprint
                )
            ],
        )

        # 1. Novel item -> create; near-duplicate -> update; replacement cue -> supersedes
        prop = ws.service.propose_memory(
            "a1",
            "be",
            [
                {
                    "kind": "module",
                    "title": "Prometheus Metrics Exporter",
                    "content": "Exports latency histograms on /metrics.",
                },
                {
                    "kind": "decision",
                    "title": "JWT Session Auth",
                    "content": (
                        "Use short-lived JWT access tokens signed with RS256 "
                        "and rotating refresh tokens."
                    ),
                },
                {
                    "kind": "decision",
                    "title": "Replace JWT Session Auth with Opaque Cookies",
                    "content": (
                        "Supersedes JWT Session Auth; no longer issue "
                        "client-side JWT tokens."
                    ),
                },
            ],
            expected_rev=rev,
        )
        assert len(prop.items) == 3
        assert prop.items[0].recommended_action == "create"
        assert prop.items[1].recommended_action == "update"
        assert prop.items[1].target_node_id == "n_auth"
        assert prop.items[2].recommended_action == "supersedes"
        assert prop.items[2].target_node_id == "n_auth"
        assert prop.items[2].staged_edge_id is not None

        # Pending proposals must stay isolated from active compilation
        compiled = ws.service.compile_context(
            "a1", canvas_id="be", query="Prometheus Opaque Cookies"
        )
        assert "Prometheus Metrics Exporter" not in compiled.text
        assert "Opaque Cookies" not in compiled.text

        # Stale expected_rev must raise RevisionConflictError
        with pytest.raises(RevisionConflictError):
            ws.service.review_proposal(
                "a1", "be", prop.proposal_id, decision="accept", expected_rev=0
            )

        # Accept proposal atomically
        accepted = ws.service.review_proposal(
            "a1", "be", prop.proposal_id, decision="accept", expected_rev=prop.working_rev
        )
        assert accepted["decision"] == "accept"
        assert "n_auth" in accepted["merged_node_ids"]
        assert len(accepted["merged_edge_ids"]) == 1
        assert ws.service.list_proposals("a1", "be") == []

        # Updated target node reflects merged content
        updated_auth = ws.store.get_working_node("be", "n_auth")
        assert "rotating refresh tokens" in updated_auth.content

        # Zero-LLM maintenance report catches UNARCHIVED_SUPERSEDED and STALE_CODE_REF
        maint = ws.service.maintenance_report("a1", "be", base_dir=tmp_path)
        codes = {f.code for f in maint.findings}
        assert "UNARCHIVED_SUPERSEDED" in codes
        assert "STALE_CODE_REF" in codes

        # Rejecting a new proposal leaves active nodes untouched
        prop2 = ws.service.propose_memory(
            "a1",
            "be",
            [{"kind": "claim", "title": "Throwaway claim", "content": "Discard me."}],
            expected_rev=accepted["working_rev"],
        )
        rejected = ws.service.review_proposal(
            "a1", "be", prop2.proposal_id, decision="reject", expected_rev=prop2.working_rev
        )
        assert rejected["decision"] == "reject"
        assert ws.service.list_proposals("a1", "be") == []
        active_titles = {n.title for n in ws.store.list_working_nodes("be") if n.status == "active"}
        assert "Throwaway claim" not in active_titles


def test_rest_and_mcp_parity_and_websocket_since_seq_replay(tmp_path: Path) -> None:
    app = create_app(tmp_path, auto_seed_demo=False)
    with TestClient(app) as client:
        # Build two conflicting capsules via REST
        client.post("/api/canvases", json={"canvas_id": "db", "title": "DB"})
        r = client.post(
            "/api/canvases/db/nodes",
            json={"expected_rev": 0, "node_id": "n_db", "kind": "module", "title": "SQLite"},
        )
        rev_db = r.json()["working_rev"]
        r = client.post(
            "/api/canvases/db/pack",
            json={
                "expected_rev": rev_db,
                "contract": CapsuleContract(
                    purpose="DB",
                    constraints=[
                        ContractConstraint(
                            statement="Single writer",
                            domain="storage",
                            key="concurrency",
                            value="single",
                            source_node_ids=["n_db"],
                        )
                    ],
                ).model_dump(),
            },
        )
        cap_db_id = r.json()["capsule"]["id"]

        client.post("/api/canvases", json={"canvas_id": "jobs", "title": "Jobs"})
        r = client.post(
            "/api/canvases/jobs/nodes",
            json={"expected_rev": 0, "node_id": "n_job", "kind": "module", "title": "Workers"},
        )
        rev_jobs = r.json()["working_rev"]
        r = client.post(
            "/api/canvases/jobs/pack",
            json={
                "expected_rev": rev_jobs,
                "contract": CapsuleContract(
                    purpose="Jobs",
                    assumptions=[
                        ContractAssumption(
                            statement="Concurrent writers",
                            domain="storage",
                            key="concurrency",
                            expected_value="parallel",
                            source_node_ids=["n_job"],
                        )
                    ],
                ).model_dump(),
            },
        )
        cap_jobs_id = r.json()["capsule"]["id"]

        # Import both via REST on root_rest
        client.post("/api/canvases", json={"canvas_id": "root_rest", "title": "Root REST"})
        r1 = client.post(
            "/api/canvases/root_rest/import",
            json={"expected_rev": 0, "capsule_id": cap_db_id},
        )
        r2 = client.post(
            "/api/canvases/root_rest/import",
            json={"expected_rev": r1.json()["working_rev"], "capsule_id": cap_jobs_id},
        )
        rest_findings = r2.json()["composition_findings"]
        assert any(f["code"] == "CONSTRAINT_KEY_CONFLICT" for f in rest_findings)

        # Validate composition endpoint returns identical L2 conflict
        val = client.post(
            "/api/canvases/root_rest/validate-composition",
            json={"enable_semantic_review": False},
        )
        assert val.status_code == 200
        assert any(f["code"] == "CONSTRAINT_KEY_CONFLICT" for f in val.json()["findings"])

        # Workspace route-compile works without canvas_id
        routed = client.post(
            "/api/workspace/route-compile",
            json={"query": "SQLite Single writer", "token_budget": 1500},
        )
        assert routed.status_code == 200
        assert routed.json()["report"]["routed_canvases"]

        # Record cursor BEFORE an external MCP process writes to the same SQLite workspace
        cursor_before = app.state.memcanvas.workspace.store.latest_event_seq()
        mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path)
        try:
            assert len(mcp.tool_definitions()) <= 10
            mcp.call_tool(
                "memcanvas_mutate",
                {"create_canvas_title": "Root MCP", "canvas_id": "root_mcp"},
            )
            mcp.call_tool(
                "memcanvas_mutate",
                {"canvas_id": "root_mcp", "import_capsule_id": cap_db_id},
            )
            mcp_res = mcp.call_tool(
                "memcanvas_mutate",
                {"canvas_id": "root_mcp", "import_capsule_id": cap_jobs_id},
            )
            mcp_findings = mcp_res["imported_capsule"]["composition_findings"]
            assert any(f["code"] == "CONSTRAINT_KEY_CONFLICT" for f in mcp_findings)

            # MCP memcanvas_compile works without canvas_id (workspace routing)
            mcp_routed = mcp.call_tool(
                "memcanvas_compile",
                {"query": "SQLite Single writer", "token_budget": 1500},
            )
            assert mcp_routed["report"]["routed_canvases"]

            # MCP memcanvas_propose stages & lists cleanly
            mcp_prop = mcp.call_tool(
                "memcanvas_propose",
                {
                    "canvas_id": "root_mcp",
                    "action": "propose",
                    "items": [
                        {
                            "kind": "decision",
                            "title": "Queue writes",
                            "content": "Serialize writes.",
                        }
                    ],
                },
            )
            assert mcp_prop["status"] == "pending"
        finally:
            mcp.workspace.close()

        # Reconnect WebSocket with since_seq=cursor_before -> replays missed MCP events in order!
        replayed_seqs: list[int] = []
        with client.websocket_connect(f"/ws/events?since_seq={cursor_before}") as ws_conn:
            for _ in range(3):
                msg = ws_conn.receive_json()
                assert msg["seq"] > cursor_before
                replayed_seqs.append(msg["seq"])
        assert replayed_seqs == sorted(replayed_seqs)
        assert len(set(replayed_seqs)) == len(replayed_seqs)
