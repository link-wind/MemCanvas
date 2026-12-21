"""Exercise the installed Codex CLI with a disposable home and loopback Responses fixture.

Run explicitly with the project's Python environment. No model credentials are inherited.
Both transports run through the desktop server and its actual run/session store.
Pass --sidecar PATH to exercise the packaged engine instead of the source server.
"""

import argparse
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app


class Responses(BaseHTTPRequestHandler):
    """Return one synthetic message per turn and retain only marker presence."""

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if payload.get("model") != "fixture":
            self.send_error(400)
            return
        inputs = json.dumps(payload["input"])
        markers = [i for i in range(1, 6) if f"OFFLINE_PROBE_{i}" in inputs]
        self.server.requests.append(markers)
        n = len(self.server.requests)
        if markers == [5]:
            # Hold the model response so the client can address a known live turn.
            self.server.busy.set()
            self.server.release.wait(timeout=30)
            self.close_connection = True
            return
        item = dict(
            id=f"msg_{n}",
            type="message",
            role="assistant",
            content=[dict(type="output_text", text=f"OFFLINE_REPLY_{n}")],
        )
        outputs = {
            entry["call_id"]: entry.get("output")
            for entry in payload["input"]
            if entry.get("type") == "function_call_output"
        }
        if n == 5:
            assert "rejected" in str(outputs["call4"]).lower()
        if n == 6:
            assert json.loads(outputs["call5"])["answers"]["lang"]["answers"] == ["English"]
        if n == 4:
            item = dict(
                type="function_call",
                name="exec_command",
                id="fc_4",
                call_id="call4",
                arguments=json.dumps({"cmd": "printf 'fixture' > example.txt"}),
            )
        if n == 5:
            question = dict(
                id="lang",
                question="What output?",
                header="Pick",
                options=[
                    dict(label="English", description="English output"),
                    dict(label="Chinese", description="Chinese output"),
                ],
            )
            item = dict(
                type="function_call",
                name="request_user_input",
                namespace="message_user",
                id="fc_5",
                call_id="call5",
                arguments=json.dumps({"questions": [question]}),
            )
        frames = [
            dict(type="response.created", response={"id": f"resp_{n}"}),
            dict(type="response.output_item.done", item=item, output_index=0),
            dict(
                type="response.completed",
                response=dict(id=f"resp_{n}", status="completed", output=[item]),
            ),
        ]
        data = "".join(f"event: {f['type']}\ndata: {json.dumps(f)}\n\n" for f in frames).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def launch(client, cid, number, session_id=None, transport="auto"):
    res = client.post(
        f"/api/canvases/{cid}/coding/runs",
        json={
            "prompt": f"OFFLINE_PROBE_{number}",
            "coding_agent": "codex",
            "model": "fixture",
            "transport": transport,
            "permission_mode": "ask" if number == 4 else "read-only",
            "session_id": session_id,
            "auto_sync_drift": False,
        },
    )
    res.raise_for_status()
    return res.json()["run_id"]


def run_turn(client, cid, number, session_id=None, transport="auto"):
    run_id = launch(client, cid, number, session_id, transport)
    rejected = answered = False
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        detail = client.get(f"/api/agent/runs/{run_id}").json()
        run = detail["run"]
        if detail["pending_approvals"]:
            approval = detail["pending_approvals"][0]
            assert number == 4 and not rejected and "example.txt" in approval["args"]["command"]
            rejected = True
            client.post(
                f"/api/agent/runs/{run_id}/approve",
                json={"approval_id": approval["approval_id"], "approved": False},
            ).raise_for_status()
        if detail["pending_questions"]:
            question = detail["pending_questions"][0]
            assert number == 4 and rejected and not answered
            answered = True
            client.post(
                f"/api/agent/runs/{run_id}/answer",
                json={
                    "question_id": question["question_id"],
                    "answers": [{"question": "What output?", "selected": ["English"]}],
                },
            ).raise_for_status()
        if run["status"] == "running":
            time.sleep(0.05)
            continue
        assert run["status"] == "completed", run["terminated_reason"]
        if number == 4:
            assert rejected and answered
        assert run["final_answer"] == f"OFFLINE_REPLY_{6 if number == 4 else number}", run[
            "final_answer"
        ]
        summary = run["cost"]["coding_summary"]
        assert summary["transport"] == ("app-server" if transport == "auto" else transport)
        if transport != "stream-json":
            assert summary["turn_id"] and summary["resolved_model"] == "fixture"
        assert summary["external_session_id"]
        return run["session_id"], summary["external_session_id"]
    raise TimeoutError(run_id)


def check_live_input(client, cid, http):
    path = "/api/agent/runs/" + launch(client, cid, 5)
    try:
        assert http.busy.wait(timeout=15), "Codex did not reach the offline model"
        detail = client.get(path).raise_for_status().json()
        turn = detail["codex_turn"]
        assert turn["can_steer"]
        data = dict(
            session_id=detail["run"]["session_id"], turn_id=turn["turn_id"], text="EXTRA_INPUT"
        )
        assert client.post(path + "/steer", json=data).raise_for_status().json()["accepted"]
        assert client.post(path + "/cancel").raise_for_status().json()["cancelled"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            detail = client.get(path).raise_for_status().json()
            run = detail["run"]
            if run["status"] != "running":
                assert run["status"] == "cancelled", run["terminated_reason"]
                assert run["cost"]["coding_summary"]["accepted_inputs"] == ["EXTRA_INPUT"]
                assert detail["codex_turn"] is None
                assert client.post(path + "/steer", json=data).status_code == 409
                return
            time.sleep(0.05)
        raise TimeoutError(path)
    finally:
        http.release.set()


@contextmanager
def packaged_engine(home, binary):
    from build_sidecar import SMOKE_TIMEOUT, _ready_frame

    env = dict(os.environ)
    if sys.platform == "darwin":
        # Finder-launched apps don't inherit the shell's Homebrew PATH.
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    args = [
        str(binary),
        "--sidecar",
        "--workspace",
        str(home / "workspace"),
        "--workspaces-root",
        str(home),
        "--port",
        "0",
        "--parent-pid",
        str(os.getpid()),
    ]
    with subprocess.Popen(
        args, cwd=home, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        frames = queue.Queue()
        reader = threading.Thread(target=_ready_frame, args=(proc.stdout, frames), daemon=True)
        reader.start()
        try:
            ready = frames.get(timeout=SMOKE_TIMEOUT)
            assert ready, "Packaged engine exited before the ready handshake"
            with httpx.Client(
                base_url=f"http://127.0.0.1:{ready['port']}", trust_env=False, timeout=15
            ) as client:
                agents = client.get("/api/coding-agents").raise_for_status().json()["agents"]
                codex = next(a for a in agents if a["id"] == "codex")
                assert codex["available"] and codex["supports_app_server"], codex
                print("Packaged engine detected", codex["version"])
                yield client
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            reader.join(timeout=1)
        assert proc.returncode == 0, proc.returncode


def check(home, repo, http, binary=None):
    def engine():
        if binary:
            return packaged_engine(home, binary)
        return TestClient(
            create_app(
                home / "workspace",
                workspaces_root=home,
                auto_seed_demo=False,
            )
        )

    with engine() as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).raise_for_status()
        cid = client.post("/api/canvases", json={"title": "Offline"}).json()["id"]
        session, thread = run_turn(client, cid, 1, transport="stream-json")
        assert run_turn(client, cid, 2, session, "stream-json") == (session, thread)
    with engine() as client:
        assert run_turn(client, cid, 3, session) == (session, thread)
        another, fresh = run_turn(client, cid, 4)
        assert another != session and fresh != thread
        assert not (repo / "example.txt").exists()
        check_live_input(client, cid, http)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sidecar", type=Path, help="Path to a packaged memcanvas-sidecar")
    args = parser.parse_args()
    binary = args.sidecar.resolve(strict=True) if args.sidecar else None
    with (
        tempfile.TemporaryDirectory() as root,
        ThreadingHTTPServer(("127.0.0.1", 0), Responses) as http,
    ):
        home = Path(root).resolve()
        repo = home / "repo"
        repo.mkdir()
        env = dict(
            HOME=str(home),
            CODEX_HOME=str(home),
            PATH=os.environ["PATH"],
            NO_PROXY="127.0.0.1,localhost",
            TERM="dumb",
        )
        subprocess.run(["git", "init", "-q", str(repo)], cwd=repo, env=env, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "-qm",
                "fixture",
                "--allow-empty",
            ],
            cwd=repo,
            env=env,
            check=True,
        )
        (home / "config.toml").write_text(f"""model_provider = "fixture"
model = "fixture"
[model_providers.fixture]
name = "local"
base_url = "http://127.0.0.1:{http.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
[analytics]
enabled = false
""")
        http.requests = []
        http.busy = threading.Event()
        http.release = threading.Event()
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            with patch.dict(os.environ, env, clear=True):
                check(home, repo, http, binary)
            assert http.requests == [[1], [1, 2], [1, 2, 3], [4], [4], [4], [5]], http.requests
            print("Passed: restart, resume, isolation, rejection, question, steer and stop.")
        finally:
            http.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
