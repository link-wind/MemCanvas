"""Phase 3 production journey through the authenticated ASGI API and a real coding process."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app


def test_phase3_workspace_journey(tmp_path: Path) -> None:
    root = tmp_path / "workspaces"
    repo = root / "repository"
    repo.mkdir(parents=True)
    source = repo / "source.py"
    source.write_text("value = 1\n", encoding="utf-8")
    git = ["git", "-C", str(repo)]

    def git_output(*args: str, input_text: str | None = None) -> str:
        return subprocess.run(
            [*git, *args], input=input_text, text=True, capture_output=True, check=True, timeout=10
        ).stdout.strip()

    git_output("init", "--initial-branch=main")
    git_output("add", "source.py")
    tree = git_output("write-tree")
    revision = git_output(
        "-c",
        "user.name=MemCanvas Test",
        "-c",
        "user.email=tests@example.invalid",
        "commit-tree",
        tree,
        input_text="Fixture\n",
    )
    git_output("update-ref", "HEAD", revision)

    cli = tmp_path / "coding-fixture"
    cli.write_text(
        f"#!{sys.executable}\n"
        + dedent("""\
            import json
            import sys
            from pathlib import Path

            packet = sys.stdin.read()
            assert "source.py" in packet
            print(json.dumps({"type": "tool_use", "name": "write", "id": "write-source",
                              "input": {"path": "source.py"}}), flush=True)
            Path("source.py").write_text("value = 2\\n", encoding="utf-8")
            print(json.dumps({"type": "tool_result", "tool_use_id": "write-source",
                              "content": "updated"}), flush=True)
            print("Updated source.", flush=True)
        """),
        encoding="utf-8",
    )
    cli.chmod(0o700)
    project = root / "project"
    token = "journey-session-token"
    app = create_app(
        root / "starter",
        auth_token=token,
        workspaces_root=root,
        providers_toml=tmp_path / "providers.toml",
    )

    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:

        def request(method: str, path: str, **kwargs):
            response = client.request(method, path, **kwargs)
            assert response.is_success, response.text
            return response

        workspace = request("POST", "/api/workspace/open", json={"workspace_dir": str(project)})
        assert workspace.json()["workspace_dir"] == str(project)
        bound = request("POST", "/api/workspace/bind-repo", json={"repo_root": str(repo)}).json()
        assert bound["repo_root"] == str(repo)
        initialized = request(
            "POST", "/api/canvases/init-from-repo", json={"title": "Repository overview"}
        ).json()
        canvas_id = initialized["canvas_id"]
        canvas_path = f"/api/canvases/{canvas_id}"
        initial_detail = request("GET", canvas_path).json()
        mounted_node = next(
            node
            for node in initial_detail["nodes"]
            if any(attachment["uri"] == "source.py" for attachment in node["attachments"])
        )
        initial_ref = next(att for att in mounted_node["attachments"] if att["uri"] == "source.py")
        assert (
            initial_ref["sha256"]
            == hashlib.sha256(source.read_bytes().removesuffix(b"\n")).hexdigest()
        )

        key = "fixture-provider-secret"
        provider = request(
            "POST",
            "/api/providers/config",
            json={
                "name": "journey",
                "base_url": "http://localhost:32112/v1",
                "api_key": key,
                "persist": True,
            },
        )
        assert provider.json()["has_override_key"] is True
        assert key not in provider.text
        assert key not in (tmp_path / "providers.toml").read_text(encoding="utf-8")
        memory = "# Project memory\n\nRecord source changes in the canvas.\n"
        memory_result = request("PUT", "/api/workspace/memory", json={"content": memory}).json()
        assert memory_result["bytes"] == len(memory.encode())
        skill = request(
            "POST",
            "/api/skills",
            json={
                "name": "Review local change",
                "description": "Verify the mounted source",
                "prompt_guidance": "Check the updated source fingerprint.",
            },
        ).json()
        assert skill["id"] == "ws:review-local-change"
        preferences = request(
            "PUT",
            "/api/workspace/coding-preferences",
            json={
                "preferred_coding_agent": "custom",
                "default_execution_mode": "direct",
                "auto_sync_drift_after_code_run": True,
                "cli_overrides": {"custom": str(cli)},
            },
        ).json()
        assert preferences["cli_overrides"] == {"custom": str(cli)}

        with client.stream(
            "POST",
            f"{canvas_path}/coding/stream",
            json={
                "prompt": "Update the mounted source.",
                "focused_node_id": mounted_node["id"],
            },
        ) as stream:
            assert stream.is_success, stream.read()
            assert stream.headers["content-type"].startswith("text/event-stream")
            events = [
                json.loads(line.removeprefix("data: "))
                for line in stream.iter_lines()
                if line.startswith("data: ")
            ]
        assert [event["event_type"] for event in events] == [
            "run.started",
            "step.started",
            "tool.called",
            "tool.completed",
            "llm.delta",
            "run.completed",
        ]
        assert source.read_text(encoding="utf-8") == "value = 2\n"
        run_id = events[0]["run_id"]
        assert all(event["run_id"] == run_id for event in events)
        summary = events[-1]["payload"]["result"]["coding_summary"]
        assert summary["changed_files"] == ["source.py"]
        (stale,) = summary["drift_report"]["stale_items"]
        assert summary["drift_report"]["has_drift"] is True
        assert stale["node_id"] == mounted_node["id"] and stale["uri"] == "source.py"
        run = request("GET", f"/api/agent/runs/{run_id}").json()
        assert run["run"]["status"] == "completed"
        assert run["run"]["cost"]["coding_summary"] == summary
        assert {span["span_type"] for span in run["spans"]} == {"compile", "process", "tool"}

        refreshed = request(
            "POST",
            f"{canvas_path}/sync-drift",
            json={
                "action": "refresh_fingerprints",
                "expected_rev": initial_detail["canvas"]["working_rev"],
                "node_ids": [mounted_node["id"]],
            },
        ).json()
        detail = request("GET", canvas_path).json()
        node = next(node for node in detail["nodes"] if node["id"] == mounted_node["id"])
        attachment = next(att for att in node["attachments"] if att["id"] == initial_ref["id"])
        assert (
            attachment["sha256"]
            == hashlib.sha256(source.read_bytes().removesuffix(b"\n")).hexdigest()
        )
        assert attachment["sha256"] != initial_ref["sha256"]
        assert not request("POST", f"{canvas_path}/sync-drift", json={}).json()["has_drift"]
        qualifier_ids = {
            edge["src_ref"].split(":")[-1]
            for edge in detail["edges"]
            if edge["relation"] == "qualifies" and edge["status"] == "active"
        }
        caveats = [
            {"condition": node["content"] or node["title"], "source_node_ids": [node["id"]]}
            for node in detail["nodes"]
            if node["id"] in qualifier_ids
        ]
        assert caveats
        capsule = request(
            "POST",
            f"{canvas_path}/pack",
            json={
                "expected_rev": refreshed["working_rev"],
                "contract": {
                    "purpose": "Record the verified repository structure.",
                    "exported_node_ids": [mounted_node["id"]],
                    "caveats_and_assumptions": caveats,
                },
            },
        ).json()["capsule"]
        assert capsule["lint_warnings"] == []
        exported = request("GET", f"{canvas_path}/export?format=markdown&download=false").json()
        assert exported["canvas_id"] == canvas_id
        assert "Repository overview" in exported["markdown"]
        assert exported["mermaid"].startswith("flowchart")
        assert f"```mermaid\n{exported['mermaid']}\n```" in exported["markdown"]
        assert exported["node_count"] > 0 and exported["edge_count"] > 0

        before_restore = request("GET", canvas_path).json()
        backup = request("GET", "/api/workspace/backup")
        assert backup.headers["content-type"] == "application/zip"
        assert "project_backup.zip" in backup.headers["content-disposition"]
        restored = request(
            "POST",
            "/api/workspace/restore",
            files={"file": ("project.zip", backup.content, "application/zip")},
            data={"target_name": "restored-project"},
        ).json()
        assert restored["workspace_dir"] == str(root / "restored-project")
        assert restored["cli_overrides_cleared"] is True
        assert request("GET", "/api/workspace/coding-preferences").json()["cli_overrides"] == {}
        assert any(canvas["id"] == canvas_id for canvas in request("GET", "/api/canvases").json())
        assert request("GET", canvas_path).json() == before_restore
        assert capsule in request("GET", "/api/capsules").json()
        assert request("GET", f"/api/agent/runs/{run_id}").json() == run
        assert request("GET", "/api/workspace/memory").json()["content"] == memory
        assert skill in request("GET", "/api/skills").json()
        assert request("GET", f"{canvas_path}/export").json() == exported
