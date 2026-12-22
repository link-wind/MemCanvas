"""Offline tests for multimodal composer attachments and cross-CLI payload forwarding."""

from __future__ import annotations

import base64
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from memcanvas_server.app import create_app
from memcanvas_server.coding.attachments import (
    MAX_IMAGE_BYTES,
    acp_prompt_blocks,
    claude_user_content,
    codex_exec_image_args,
    codex_turn_input,
    load_attachment,
    store_attachment,
)

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2d8AAAAASUVORK5CYII="
)


def _init_git(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.invalid"], check=True)
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)


def _make_executable(path: Path, body: str) -> str:
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


def _wait_run(client: TestClient, run_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = client.get(f"/api/agent/runs/{run_id}").json()
        if detail["run"]["status"] in {"completed", "failed", "cancelled"}:
            return detail["run"]
        time.sleep(0.05)
    raise AssertionError(f"Run {run_id} did not finish in time")


def test_attachment_upload_preview_delete_and_limits(tmp_path):
    ws = tmp_path / "ws"
    app = create_app(workspace_dir=ws)
    with TestClient(app) as client:
        canvas_id = client.post("/api/canvases", json={"title": "Attach"}).json()["id"]

        # Upload valid PNG image
        res = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("shot.png", PNG_1X1, "image/png")},
        )
        assert res.status_code == 200
        img = res.json()
        assert img["kind"] == "image"
        assert img["media_type"] == "image/png"
        assert img["size_bytes"] == len(PNG_1X1)
        assert img["id"].startswith("att_")

        # Preview returns raw bytes
        raw = client.get(img["url"])
        assert raw.status_code == 200
        assert raw.content == PNG_1X1
        assert raw.headers["content-type"].startswith("image/png")

        # Upload text snippet
        snippet = "line 1\nline 2\nline 3\n"
        txt = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("error.log", snippet.encode("utf-8"), "text/plain")},
        )
        assert txt.status_code == 200
        t_data = txt.json()
        assert t_data["kind"] == "text"
        assert t_data["line_count"] == 4
        assert "line 2" in t_data["preview_text"]

        # Empty file rejected
        empty = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("empty.txt", b"", "text/plain")},
        )
        assert empty.status_code in {400, 422}

        # Oversized image (>10 MiB) rejected
        too_big = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("huge.png", b"x" * (MAX_IMAGE_BYTES + 1), "image/png")},
        )
        assert too_big.status_code in {400, 422}

        # Unsafe traversal ID rejected
        bad = client.get(f"/api/canvases/{canvas_id}/composer-attachments/..%2Fsecret")
        assert bad.status_code in {400, 404, 422}

        # Delete removes both metadata and blob
        deleted = client.delete(img["url"])
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get(img["url"]).status_code == 404


def test_attachment_cli_payload_builders(tmp_path):
    ws = tmp_path / "ws"
    img_meta = store_attachment(ws, "c1", filename="ui.png", content_type="image/png", data=PNG_1X1)
    txt_meta = store_attachment(
        ws, "c1", filename="trace.log", content_type="text/plain", data=b"ValueError: boom\n"
    )
    resolved = [load_attachment(ws, img_meta.id), load_attachment(ws, txt_meta.id)]

    codex_in = codex_turn_input("check this", resolved)
    assert codex_in[0] == {"type": "text", "text": "check this"}
    assert codex_in[1]["type"] == "localImage"
    assert codex_in[1]["path"].endswith(".png")
    assert len(codex_in) == 2

    exec_args = codex_exec_image_args(resolved)
    assert exec_args == ["-i", str(resolved[0].path)]

    claude_blocks = claude_user_content("check this", resolved)
    assert isinstance(claude_blocks, list)
    assert claude_blocks[1]["type"] == "image"
    assert claude_blocks[1]["source"]["media_type"] == "image/png"
    assert base64.b64decode(claude_blocks[1]["source"]["data"]) == PNG_1X1
    # Text-only keeps plain str for backward compatibility
    assert claude_user_content("plain only", [resolved[1]]) == "plain only"

    acp_blocks = acp_prompt_blocks("check this", resolved)
    assert acp_blocks[1]["type"] == "image"
    assert acp_blocks[1]["mimeType"] == "image/png"
    assert base64.b64decode(acp_blocks[1]["data"]) == PNG_1X1


def test_codex_app_server_receives_local_image_and_queued_attachments(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_git(repo)
    capture = tmp_path / "codex-inputs.jsonl"
    fake_codex = _make_executable(
        tmp_path / "fake_codex.py",
        f"""
import json, sys
if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.177.4-test")
    raise SystemExit(0)
cwd = None
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    rid = msg.get("id")
    if m == "initialize":
        print(json.dumps({{"id": rid, "result": {{}}}}), flush=True)
    elif m in ("thread/start", "thread/resume"):
        cwd = msg["params"]["cwd"]
        tid = msg["params"].get("threadId") or "thr_1"
        print(json.dumps({{"id": rid, "result": {{
            "thread": {{"id": tid, "cwd": cwd}},
            "cwd": cwd,
            "model": "gpt-5.4",
            "approvalPolicy": msg["params"]["approvalPolicy"],
            "approvalsReviewer": "user",
            "sandbox": {{"type": "readOnly"}},
        }}}}), flush=True)
    elif m == "turn/start":
        with open({str(capture)!r}, "a", encoding="utf-8") as f:
            f.write(json.dumps(msg["params"]["input"]) + "\\n")
        print(json.dumps({{"id": rid, "result": {{"turn": {{"id": "turn_1"}}}}}}), flush=True)
        print(json.dumps({{"method": "item/completed", "params": {{
            "threadId": "thr_1", "turnId": "turn_1",
            "item": {{"id": "m1", "type": "agentMessage", "text": "saw attachments"}}
        }}}}), flush=True)
        print(json.dumps({{"method": "turn/completed", "params": {{
            "threadId": "thr_1", "turn": {{"id": "turn_1", "status": "completed"}}
        }}}}), flush=True)
""",
    )
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", fake_codex)
    app = create_app(workspace_dir=ws)
    with TestClient(app) as client:
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).status_code == 200
        canvas_id = client.post("/api/canvases", json={"title": "CodexImg"}).json()["id"]
        img = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("bug.png", PNG_1X1, "image/png")},
        ).json()
        log = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("stack.log", b"Traceback: line 42\n", "text/plain")},
        ).json()

        # Invalid attachment ID rejected before launching run
        bad_run = client.post(
            f"/api/canvases/{canvas_id}/coding/runs",
            json={
                "prompt": "check",
                "coding_agent": "codex",
                "permission_mode": "read-only",
                "attachments": [{"id": "../evil"}],
            },
        )
        assert bad_run.status_code in {400, 422}

        launched = client.post(
            f"/api/canvases/{canvas_id}/coding/runs",
            json={
                "prompt": "Inspect screenshot and log",
                "coding_agent": "codex",
                "permission_mode": "read-only",
                "attachments": [{"id": img["id"]}, {"id": log["id"]}],
            },
        )
        assert launched.status_code == 200
        run_data = _wait_run(client, launched.json()["run_id"])
        assert run_data["status"] == "completed"
        assert len(run_data["config"]["attachments"]) == 2

        sent_inputs = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
        assert len(sent_inputs) == 1
        assert sent_inputs[0][0]["type"] == "text"
        assert "Traceback: line 42" in sent_inputs[0][0]["text"]
        assert sent_inputs[0][1]["type"] == "localImage"
        assert os.path.isfile(sent_inputs[0][1]["path"])

        # Queued turn preserves attachments too
        sess_id = launched.json()["session_id"]
        q = client.post(
            f"/api/agent/sessions/{sess_id}/queue",
            json={
                "prompt": "Queued check",
                "coding_agent": "codex",
                "permission_mode": "read-only",
                "attachments": [{"id": img["id"]}],
            },
        )
        assert q.status_code == 200
        qid = q.json()["id"]
        assert q.json()["attachments"][0]["id"] == img["id"]
        delivered = client.post(f"/api/agent/sessions/{sess_id}/queue/{qid}/send-now", json={"steer": False})
        assert delivered.status_code == 200
        qrun = _wait_run(client, delivered.json()["run_id"])
        assert qrun["status"] == "completed"
        sent_inputs = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
        assert len(sent_inputs) == 2
        assert sent_inputs[1][1]["type"] == "localImage"


def test_claude_control_session_receives_multimodal_image_blocks(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_git(repo)
    capture = tmp_path / "claude-user.json"
    fake_claude = _make_executable(
        tmp_path / "fake_claude.py",
        f"""
import json, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.317 (Claude Code)")
    raise SystemExit(0)
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("type") == "control_request":
        rid = msg["request_id"]
        print(json.dumps({{"type": "control_response", "response": {{"subtype": "success", "request_id": rid, "response": {{}}}}}}), flush=True)
    elif msg.get("type") == "user":
        with open({str(capture)!r}, "w", encoding="utf-8") as f:
            json.dump(msg["message"]["content"], f)
        print(json.dumps({{"type": "assistant", "session_id": "cl_1", "message": {{"content": [{{"type": "text", "text": "claude saw image"}}]}} }}), flush=True)
        print(json.dumps({{"type": "result", "subtype": "success", "session_id": "cl_1", "result": "claude saw image"}}), flush=True)
        break
""",
    )
    monkeypatch.setenv("MEMCANVAS_CLAUDE_BIN", fake_claude)
    app = create_app(workspace_dir=ws)
    with TestClient(app) as client:
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).status_code == 200
        canvas_id = client.post("/api/canvases", json={"title": "ClaudeImg"}).json()["id"]
        img = client.post(
            f"/api/canvases/{canvas_id}/composer-attachments",
            files={"file": ("shot.png", PNG_1X1, "image/png")},
        ).json()
        launched = client.post(
            f"/api/canvases/{canvas_id}/coding/runs",
            json={
                "prompt": "Describe screenshot",
                "coding_agent": "claude",
                "permission_mode": "read-only",
                "attachments": [{"id": img["id"]}],
            },
        )
        assert launched.status_code == 200
        run_data = _wait_run(client, launched.json()["run_id"])
        assert run_data["status"] == "completed"
        blocks = json.loads(capture.read_text(encoding="utf-8"))
        assert isinstance(blocks, list)
        assert blocks[0]["type"] == "text"
        assert blocks[1]["type"] == "image"
        assert blocks[1]["source"]["media_type"] == "image/png"
        assert base64.b64decode(blocks[1]["source"]["data"]) == PNG_1X1
