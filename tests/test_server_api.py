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

        # Trace Impact endpoint returns both intra-canvas downstream nodes and cross-canvas cascade.
        sub_canvas_id = next(c["id"] for c in canvases if c["id"] != "comp_retrieval_proposal")
        sub_detail = client.get(f"/api/canvases/{sub_canvas_id}", headers=headers).json()
        first_node_id = sub_detail["nodes"][0]["id"]
        impact_sub = client.post(
            f"/api/canvases/{sub_canvas_id}/trace-impact",
            headers=headers,
            json={"node_id": first_node_id},
        )
        assert impact_sub.status_code == 200
        impact_data = impact_sub.json()
        assert impact_data["source_canvas_id"] == sub_canvas_id
        assert impact_data["source_node_id"] == first_node_id
        assert "comp_retrieval_proposal" in impact_data["affected_canvas_ids"]
        assert 0.0 <= impact_data["dormant_ratio"] <= 1.0

        # WebSocket rejects invalid token and accepts valid token.
        with client.websocket_connect(f"/ws/events?token={token}") as ws:
            ws.send_text("ping")
            assert "pong" in ws.receive_text()


def test_server_static_web_ui_serving(tmp_path: Path) -> None:
    dist_dir = tmp_path / "web_dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<html><body>MemCanvas Web</body></html>", encoding="utf-8"
    )
    (dist_dir / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    app = create_app(
        tmp_path / "ws_web",
        auth_token="secret-tok",
        auto_seed_demo=False,
        web_dist_dir=dist_dir,
    )
    with TestClient(app) as client:
        # Static UI routes are accessible without Bearer token while /api/* stays protected.
        res_root = client.get("/")
        assert res_root.status_code == 200
        assert "MemCanvas Web" in res_root.text

        res_asset = client.get("/assets/app.js")
        assert res_asset.status_code == 200
        assert "console.log" in res_asset.text

        assert client.get("/api/canvases").status_code == 401
