"""Wave 1 security hardening and core correctness regression tests."""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.app import create_app
from memcanvas_server.ingestion.pipeline import (
    _SafeRedirectHandler,
    _validate_public_http_url,
    ingest_markdown_text,
)
from starlette.websockets import WebSocketDisconnect


def test_corpus_upload_sanitizes_path_traversal_before_writing(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    app = create_app(ws_dir, auto_seed_demo=False)
    memory_file = ws_dir / "MEMORY.md"
    memory_file.write_text("# Original Memory\n", encoding="utf-8")
    escape_target = tmp_path / "escaped_pwn.txt"

    with TestClient(app) as client:
        resp1 = client.post(
            "/api/corpus/upload",
            files={"file": ("../MEMORY.md", b"INJECTED", "text/markdown")},
        )
        assert resp1.status_code == 200
        assert memory_file.read_text(encoding="utf-8") == "# Original Memory\n"
        assert resp1.json()["document"]["file_path"].startswith("corpus/")

        resp2 = client.post(
            "/api/corpus/upload",
            files={"file": (str(escape_target), b"PWNED", "text/plain")},
        )
        assert resp2.status_code == 200
        assert not escape_target.exists()
        assert resp2.json()["document"]["file_path"].startswith("corpus/")

    # Direct pipeline call also confines writes inside corpus_dir
    ws = MemCanvasWorkspace(":memory:")
    corpus_dir = tmp_path / "direct_ws" / "corpus"
    doc, _ = ingest_markdown_text(
        ws.store,
        corpus_dir,
        title="Traversal Attempt",
        text="payload",
        filename="../../outside.md",
    )
    assert doc.file_path.startswith("corpus/")
    assert not (tmp_path / "outside.md").exists()


def test_code_preview_enforces_workspace_root_confinement(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    outside_secret = tmp_path / "secret.env"
    outside_secret.write_text("SECRET_KEY=super_secret\n", encoding="utf-8")

    app = create_app(ws_dir, auto_seed_demo=False)
    inside_code = ws_dir / "artifacts" / "demo.py"
    inside_code.write_text("print('safe')\n", encoding="utf-8")

    with TestClient(app) as client:
        blocked = client.post(
            "/api/attachments/code-preview",
            json={"uri": str(outside_secret)},
        )
        assert blocked.status_code == 403

        allowed = client.post(
            "/api/attachments/code-preview",
            json={"uri": "artifacts/demo.py"},
        )
        assert allowed.status_code == 200
        assert "print('safe')" in allowed.json()["content"]


def test_artifact_csp_token_isolation_health_leak_and_ws_origin(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    token = "test-master-token-256bit"
    app = create_app(ws_dir, auth_token=token, auto_seed_demo=False)
    (ws_dir / "artifacts" / "demo.html").write_text("<h1>Hi</h1>", encoding="utf-8")
    (ws_dir / "artifacts" / "icon.svg").write_text("<svg></svg>", encoding="utf-8")
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # Unauthenticated /api/health must not leak workspace paths
        health_anon = client.get("/api/health").json()
        assert health_anon["status"] == "ok"
        assert "workspace" not in health_anon

        health_authed = client.get("/api/health", headers=headers).json()
        assert "workspace" in health_authed

        # HTML must reject ?token= query auth and enforce connect-src 'none' CSP
        html_query = client.get(f"/api/artifacts/raw/demo.html?token={token}")
        assert html_query.status_code == 401

        html_bearer = client.get("/api/artifacts/raw/demo.html", headers=headers)
        assert html_bearer.status_code == 200
        csp_html = html_bearer.headers.get("content-security-policy", "")
        assert "sandbox allow-scripts" in csp_html
        assert "connect-src 'none'" in csp_html
        assert html_bearer.headers.get("referrer-policy") == "no-referrer"

        # SVG enforces scriptless sandbox CSP
        svg_resp = client.get(f"/api/artifacts/raw/icon.svg?token={token}")
        assert svg_resp.status_code == 200
        csp_svg = svg_resp.headers.get("content-security-policy", "")
        assert "sandbox;" in csp_svg
        assert "allow-scripts" not in csp_svg

        # WebSocket rejects cross-site Origin header (CSWSH guard)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                f"/ws/events?token={token}",
                headers={"Origin": "https://evil.example"},
            ):
                pass

        with client.websocket_connect(
            f"/ws/events?token={token}",
            headers={"Origin": "http://127.0.0.1:1420"},
        ) as ws_conn:
            ws_conn.send_text("ping")
            assert "pong" in ws_conn.receive_text()


def test_ssrf_blocks_cgnat_multicast_ipv4_mapped_and_3xx_redirect() -> None:
    for blocked_url in [
        "http://100.64.0.1/metadata",
        "http://224.0.0.1/mcast",
        "http://[::ffff:127.0.0.1]:8765/api/health",
    ]:
        with pytest.raises(ValueError):
            _validate_public_http_url(blocked_url)

    handler = _SafeRedirectHandler()
    req = urllib.request.Request("https://example.com/start")
    with pytest.raises(ValueError, match="Blocked"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1:8765/api/health")


def test_node_upsert_preserves_capsule_metadata_and_allows_clearing_progress(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "ws", auto_seed_demo=True, demo_template="media_app")
    with TestClient(app) as client:
        detail = client.get("/api/canvases/media_app_arch").json()
        rev = detail["canvas"]["working_rev"]
        cap_node = next(n for n in detail["nodes"] if n["kind"] == "capsule")
        original_meta = dict(cap_node["metadata"])
        assert "capsule_id" in original_meta

        # Updating without metadata field preserves capsule_id / source_canvas_id
        upd = client.post(
            "/api/canvases/media_app_arch/nodes",
            json={
                "expected_rev": rev,
                "node_id": cap_node["id"],
                "kind": "capsule",
                "title": cap_node["title"],
                "content": cap_node["content"],
            },
        )
        assert upd.status_code == 200
        assert upd.json()["node"]["metadata"] == original_meta
        rev = upd.json()["working_rev"]

        # Setting progress and then explicitly clearing progress=None works
        mod = next(n for n in detail["nodes"] if n["kind"] == "module")
        set_prog = client.post(
            "/api/canvases/media_app_arch/nodes",
            json={
                "expected_rev": rev,
                "node_id": mod["id"],
                "kind": "module",
                "title": mod["title"],
                "content": mod["content"],
                "progress": "building",
            },
        ).json()
        assert set_prog["node"]["progress"] == "building"

        clear_prog = client.post(
            "/api/canvases/media_app_arch/nodes",
            json={
                "expected_rev": set_prog["working_rev"],
                "node_id": mod["id"],
                "kind": "module",
                "title": mod["title"],
                "content": mod["content"],
                "progress": None,
            },
        ).json()
        assert clear_prog["node"]["progress"] is None


def test_trace_impact_follows_engineering_and_epistemic_directions(tmp_path: Path) -> None:
    app = create_app(tmp_path / "ws", auto_seed_demo=True, demo_template="media_app")
    with TestClient(app) as client:
        # m_ui_layer --depends_on--> cap_playback, art_player_ui --implements--> m_ui_layer
        impact = client.post(
            "/api/canvases/media_app_arch/trace-impact",
            json={"node_id": "cap_playback"},
        ).json()
        assert "m_ui_layer" in impact["affected_node_ids"]
        assert "art_player_ui" in impact["affected_node_ids"]

        # Missing run or missing canvas returns clean HTTP 404 (not 500 TypeError/IntegrityError)
        assert client.get("/api/agent/runs/run_does_not_exist").status_code == 404
        assert (
            client.post(
                "/api/canvases/canvas_does_not_exist/pack",
                json={"expected_rev": 0, "contract": {"purpose": "x"}},
            ).status_code
            == 404
        )


def test_providers_endpoint_prefers_openai_when_api_key_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MAGPIE_BASE_URL", raising=False)
    monkeypatch.delenv("MAGPIE_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123")
    app = create_app(tmp_path / "ws", auto_seed_demo=False)
    with TestClient(app) as client:
        res = client.get("/api/providers")
        assert res.status_code == 200
        data = res.json()
        assert data["default_provider"] == "openai"
        openai_item = next(p for p in data["providers"] if p["name"] == "openai")
        assert openai_item["configured"] is True
