"""Phase 4 server API integration tests (providers, vision, ACP, merge, symbols, PDF file)."""

from __future__ import annotations

import stat
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from fastapi.testclient import TestClient
from memcanvas.domain.models import Document
from memcanvas_server.app import create_app
from pypdf import PdfWriter

_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "--initial-branch=main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "core.py").write_text(
        "class Engine:\n    def run(self) -> int:\n        return 1\n",
        encoding="utf-8",
    )
    (repo / "src" / "api.py").write_text(
        "from src.core import Engine\n\ndef handle() -> int:\n    return Engine().run()\n",
        encoding="utf-8",
    )
    _git(repo, "add", "--all")
    _git(repo, "commit", "-m", "initial")


def test_semantic_compile(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    app = create_app(ws_dir, workspaces_root=tmp_path)

    class _StubEmbedder:
        def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]:
            out = []
            for text in texts:
                if "slowdown" in text.lower() or "latency" in text.lower():
                    out.append((1.0, 0.0))
                else:
                    out.append((0.0, 1.0))
            return out

    with TestClient(app) as client:
        cvs = client.post("/api/canvases", json={"title": "Semantic"}).json()
        cid = cvs["id"]
        n1 = client.post(
            f"/api/canvases/{cid}/nodes",
            json={"expected_rev": 0, "kind": "claim", "title": "Billing", "content": "Invoices"},
        ).json()
        n2 = client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": n1["working_rev"],
                "kind": "claim",
                "title": "Latency SLO",
                "content": "Keep p99 latency low",
            },
        ).json()

        app.state.memcanvas._hybrid_embedder = _StubEmbedder()
        comp = client.post(
            f"/api/canvases/{cid}/compile",
            json={"query": "slowdown", "token_budget": 55, "enable_semantic": True},
        )
        assert comp.status_code == 200
        body = comp.json()
        assert body["included_refs"][0] == f"{cid}@HEAD:{n2['node']['id']}"


def test_code_symbols(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_repo(repo)
    app = create_app(ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    with TestClient(app) as client:
        # Unbound code-symbols returns repo_bound=False cleanly
        unbound = client.get("/api/workspace/code-symbols")
        assert unbound.status_code == 200
        assert unbound.json()["repo_bound"] is False

        bind = client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        assert bind.status_code == 200

        # Code symbols impact query
        sym = client.get("/api/workspace/code-symbols", params={"file_path": "src/core.py"})
        assert sym.status_code == 200
        sym_body = sym.json()
        assert sym_body["repo_bound"] is True
        assert any(s["name"] == "Engine.run" for s in sym_body["matched_symbols"])
        assert sym_body["direct_importers"] == ["src/api.py"]

        bad_sym = client.get("/api/workspace/code-symbols", params={"file_path": "../escape.py"})
        assert bad_sym.status_code == 422



def test_acp_transport_via_coding_stream_endpoint(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_repo(repo)
    mock_agy = tmp_path / "mock_agy.py"
    mock_agy.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "assert sys.argv[1:3] == ['acp', '--stdio']\n"
        "def send(**m): print(json.dumps({'jsonrpc':'2.0', **m}), flush=True)\n"
        "for raw in sys.stdin:\n"
        "    msg = json.loads(raw)\n"
        "    m = msg.get('method')\n"
        "    if m == 'initialize':\n"
        "        send(id=msg['id'], result={'protocolVersion': 1})\n"
        "    elif m == 'session/new':\n"
        "        send(id=msg['id'], result={'sessionId': 'acp_sess_1'})\n"
        "    elif m == 'session/prompt':\n"
        "        send(method='session/update', params={'sessionId':'acp_sess_1','update':{\n"
        "            'sessionUpdate':'agent_message_chunk',\n"
        "            'content':{'type':'text','text':'ACP OK'}\n"
        "        }})\n"
        "        send(id=msg['id'], result={'stopReason': 'end_turn'})\n"
        "        break\n",
        encoding="utf-8",
    )
    mock_agy.chmod(mock_agy.stat().st_mode | stat.S_IXUSR)

    app = create_app(ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)
    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        client.put(
            "/api/workspace/coding-preferences",
            json={"preferred_coding_agent": "agy", "cli_overrides": {"agy": str(mock_agy)}},
        )
        cvs = client.post("/api/canvases", json={"title": "ACP Canvas"}).json()

        # Non-ACP agent fails fast with 422
        bad = client.post(
            f"/api/canvases/{cvs['id']}/coding/runs",
            json={"prompt": "test", "coding_agent": "codex", "transport": "acp"},
        )
        assert bad.status_code == 422

        # AGY with transport="acp" streams cleanly over SSE
        res = client.post(
            f"/api/canvases/{cvs['id']}/coding/stream",
            json={"prompt": "say ok", "coding_agent": "agy", "transport": "acp"},
        )
        assert res.status_code == 200
        body = res.text
        assert "ACP OK" in body
        assert '"transport": "acp"' in body
        assert "event: run.completed" in body


def test_corpus_pdf_file_endpoint_auth_and_confinement(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    token = "test-secret-token"
    app = create_app(ws_dir, auth_token=token, workspaces_root=tmp_path)

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    pdf_path = tmp_path / "sample.pdf"
    with pdf_path.open("wb") as fh:
        writer.write(fh)
    pdf_bytes = pdf_path.read_bytes()

    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {token}"}
        up = client.post(
            "/api/corpus/upload",
            headers=headers,
            files={"file": ("paper.pdf", pdf_bytes, "application/pdf")},
        )
        assert up.status_code == 200
        doc_id = up.json()["document"]["id"]

        # Unauthenticated request rejected
        unauth = client.get(f"/api/corpus/documents/{doc_id}/file")
        assert unauth.status_code == 401

        # Authenticated request serves raw PDF with nosniff
        ok = client.get(f"/api/corpus/documents/{doc_id}/file", headers=headers)
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("application/pdf")
        assert ok.headers["x-content-type-options"] == "nosniff"
        assert ok.content.startswith(b"%PDF")

        # Out-of-corpus path stored in DB is rejected with 404
        outside = tmp_path / "secret.pdf"
        outside.write_bytes(pdf_bytes)
        state = app.state.memcanvas
        state.workspace.store.save_document(
            Document(id="doc_escape", title="Escape", source_type="pdf", file_path=str(outside)),
            [],
        )
        esc = client.get("/api/corpus/documents/doc_escape/file", headers=headers)
        assert esc.status_code == 404
