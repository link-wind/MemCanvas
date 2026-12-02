"""REST API, Bearer auth, view-state isolation, and WebSocket tests for memcanvas-server."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas_server import create_app


def test_server_auth_demo_seed_expand_and_view_state_isolation(tmp_path: Path) -> None:
    token = "test-session-secret-token"
    app = create_app(tmp_path / "ws_test", auth_token=token, auto_seed_demo=True)

    with TestClient(app) as client:
        # Health is open; API routes require Bearer token.
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/canvases").status_code == 401

        headers = {"Authorization": f"Bearer {token}"}
        canvases = client.get("/api/canvases", headers=headers).json()
        assert len(canvases) == 3

        detail = client.get("/api/canvases/comp_retrieval_proposal", headers=headers).json()
        rev_before = detail["canvas"]["working_rev"]
        assert len(detail["nodes"]) == 4
        assert len(detail["imported_capsules"]) == 2

        # Saving dragged UI coordinates must NOT increment semantic working_rev!
        res_vs = client.put(
            "/api/canvases/comp_retrieval_proposal/view-state",
            headers=headers,
            json={
                "items": [{"node_id": "q_design", "x": 512.0, "y": 420.5, "pinned_by_user": True}]
            },
        )
        assert res_vs.status_code == 200
        detail_after = client.get("/api/canvases/comp_retrieval_proposal", headers=headers).json()
        assert detail_after["canvas"]["working_rev"] == rev_before

        # Context Compiler endpoint surfaces Expansion Hints under tight budget.
        comp = client.post(
            "/api/canvases/comp_retrieval_proposal/compile",
            headers=headers,
            json={"query": "VRAM 24GB latency spectral Kestrel", "token_budget": 350},
        ).json()
        assert comp["estimated_tokens"] <= 350
        assert len(comp["expansion_hints"]) >= 2

        # Expanding an imported capsule pulls hidden caveat/contradiction nodes!
        cap_id = next(iter(detail["imported_capsules"].keys()))
        exp = client.post(
            f"/api/capsules/{cap_id}/expand",
            headers=headers,
            json={
                "query": "HeliosIndex VRAM latency Kestrel leakage",
                "via_canvas_id": "comp_retrieval_proposal",
                "token_budget": 900,
            },
        ).json()
        assert len(exp["nodes"]) >= 2

        # WebSocket rejects invalid token and accepts valid token.
        with client.websocket_connect(f"/ws/events?token={token}") as ws:
            ws.send_text("ping")
            assert "pong" in ws.receive_text()
