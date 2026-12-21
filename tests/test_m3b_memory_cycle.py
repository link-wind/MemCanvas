"""Comprehensive tests for M3B: module index, context packing gate, worktree impact, candidate review, unified MCP/search/compile visibility & acceptance 5.7."""

from __future__ import annotations

import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from scripted_dialect import ScriptedDialect
from fastapi.testclient import TestClient
from memcanvas.domain.models import Attachment, NodeViewState
from memcanvas.engine.artifacts import _fingerprint_code_bytes
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas_mcp.server import MemCanvasMCPServer

from memcanvas_server.app import create_app
from memcanvas_server.coding.worktree import create_worktree
from memcanvas_server.orchestration.memory_cycle import pack_item_context


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True
    ).stdout.strip()


def _init_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / "src").mkdir()
    (repo / "src" / "boot.py").write_text("def boot():\n    return 291\n", encoding="utf-8")
    (repo / "src" / "pack.py").write_text("def pack():\n    return 'onedir'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _file_sha(path: Path) -> str:
    return _fingerprint_code_bytes(path.read_bytes(), None, None)[0]


def test_m3b_module_index_preserves_human_decisions_and_layout(tmp_path: Path):
    """Task 5.1: First open skips static scan; incremental refresh finds candidates without overwriting human nodes or manual layout."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "Arch"}).json()["id"]
        # Human adds a decision node & pins manual layout coordinates
        node = client.post(
            f"/api/canvases/{cid}/nodes",
            json={
                "expected_rev": 0,
                "kind": "decision",
                "title": "Keep macOS onedir packaging",
                "content": "Human architectural decision",
            },
        ).json()["node"]
        ws = app.state.memcanvas.workspace
        ws.store.upsert_view_state(
            NodeViewState(canvas_id=cid, node_id=node["id"], x=321.5, y=654.0, pinned_by_user=True)
        )

        # Initial module index without running static scan
        idx0 = client.get(f"/api/canvases/{cid}/modules").json()
        assert "static_index_deferred" in idx0["missing_info"]
        assert idx0["modules"][0]["provenance"] == "human_decision"
        assert idx0["modules"][0]["position"] == {"x": 321.5, "y": 654.0}

        # Incremental static refresh discovers `src` candidate without overwriting human node or layout!
        idx1 = client.post(f"/api/canvases/{cid}/modules/refresh").json()
        assert idx1["static_refreshed"] is True
        assert any(c["module_key"] == "src" and c["provenance"] == "code_analysis" for c in idx1["inferred_candidates"])
        live_node = ws.store.get_working_node(cid, node["id"])
        assert live_node.content == "Human architectural decision"
        vs = {v.node_id: v for v in ws.store.list_view_states(cid)}[node["id"]]
        assert (vs.x, vs.y, vs.pinned_by_user) == (321.5, 654.0, True)


def test_m3b_context_packing_blocks_truncated_constraint_and_code_drift(tmp_path: Path, monkeypatch):
    """Task 5.3: Required constraint exceeding budget or drifted code_ref blocks the dependent item and records omissions."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)
    ScriptedDialect(monkeypatch, app)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "Pack"}).json()["id"]
        ws = app.state.memcanvas.workspace

        boot_path = repo / "src" / "boot.py"
        mod = ws.canvas.upsert_node(
            "human",
            cid,
            expected_rev=0,
            kind="module",
            title="Boot Module",
            content="Handles startup.",
            attachments=[
                Attachment(
                    type="code_ref",
                    uri="src/boot.py",
                    title="boot.py",
                    sha256=_file_sha(boot_path),
                )
            ],
        )[0]
        hard_constraint = ws.canvas.upsert_node(
            "human",
            cid,
            expected_rev=1,
            kind="decision",
            title="Single Instance Hard Constraint",
            content=("Never spawn duplicate engine instances. " * 60),
            metadata={"severity": "hard", "constraint": True},
        )[0]
        ws.canvas.link_nodes(
            "human",
            cid,
            expected_rev=2,
            src_ref=f"{cid}@HEAD:{mod.id}",
            dst_ref=f"{cid}@HEAD:{hard_constraint.id}",
            relation="depends_on",
        )

        # Tiny budget truncates required hard constraint -> MUST block!
        task = {"canvas_id": cid}
        item = {"item_key": "boot_fix", "node_refs": [mod.id], "frozen": {}}
        draft = {"authorization": {"item_nodes": {}}}
        manifest_small = pack_item_context(app.state.memcanvas, task, item, draft, token_budget=20)
        assert any(e["code"] == "required_constraint_truncated" for e in manifest_small["blocking_errors"])

        # Adequate budget passes when code_ref is clean
        manifest_ok = pack_item_context(app.state.memcanvas, task, item, draft, token_budget=4000)
        assert manifest_ok["blocking_errors"] == []
        assert {r["node_id"] for r in manifest_ok["selected_refs"]} == {mod.id, hard_constraint.id}

        # Mutate src/boot.py -> code_ref_drift blocks dependent item!
        boot_path.write_text("def boot():\n    return 999\n", encoding="utf-8")
        manifest_drift = pack_item_context(app.state.memcanvas, task, item, draft, token_budget=4000)
        assert any(e["code"] == "code_ref_drift" for e in manifest_drift["blocking_errors"])


def test_m3b_worktree_candidate_impact_does_not_pollute_mainline(tmp_path: Path):
    """Task 5.4: Unmerged worktree impact stays strictly scoped as worktree_candidate without modifying mainline nodes."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "Impact"}).json()["id"]
        ws = app.state.memcanvas.workspace
        sha_before = _file_sha(repo / "src" / "boot.py")
        n_boot = ws.canvas.upsert_node(
            "human",
            cid,
            expected_rev=0,
            kind="module",
            title="Boot",
            content="Mainline boot",
            attachments=[Attachment(type="code_ref", uri="src/boot.py", title="boot.py", sha256=sha_before)],
        )[0]
        n_ui = ws.canvas.upsert_node("human", cid, expected_rev=1, kind="module", title="UI Shell", content="Depends on Boot")[0]
        ws.canvas.link_nodes(
            "human",
            cid,
            expected_rev=2,
            src_ref=f"{cid}@HEAD:{n_ui.id}",
            dst_ref=f"{cid}@HEAD:{n_boot.id}",
            relation="depends_on",
        )
        rev_before = ws.store.get_canvas(cid).working_rev

        ws.runs.create_session("s_wt", cid, title="WT", executor="codex")
        ws.runs.create_run(
            AgentRunRecord(
                id="r_wt", canvas_id=cid, session_id="s_wt", actor_id="human",
                model="m", prompt="edit", status="completed", created_at=datetime.now(UTC).isoformat(),
            )
        )
        env = create_worktree(ws, ws_dir, repo, "r_wt")
        (Path(env.worktree_path) / "src" / "boot.py").write_text("def boot():\n    return 50\n", encoding="utf-8")

        imp = client.get(
            f"/api/canvases/{cid}/worktree-impact", params={"checkout_id": env.checkout_id}
        ).json()
        assert imp["scope"] == "worktree_candidate"
        assert imp["mainline_untouched"] is True
        assert any(n["id"] == n_boot.id for n in imp["directly_affected_nodes"])
        assert any(n["id"] == n_ui.id for n in imp["downstream_affected_nodes"])
        # Mainline working_rev & code_ref fingerprint untouched!
        assert ws.store.get_canvas(cid).working_rev == rev_before
        assert ws.store.get_working_node(cid, n_boot.id).attachments[0].sha256 == sha_before


def test_m3b_acceptance_selective_adoption_unified_mcp_visibility_and_version_trace(tmp_path: Path, monkeypatch):
    """Tasks 5.2, 5.5, 5.6, 5.7: Accept one decision, reject another, defer a third -> verify Desktop, Search, Expand, Compile & MCP only expose accepted knowledge + full provenance & historical snapshot compare."""
    ws_dir = tmp_path / "ws"
    repo = tmp_path / "repo"
    head_sha = _init_repo(repo)
    app = create_app(workspace_dir=ws_dir, workspaces_root=tmp_path, allow_any_workspace=True)
    ScriptedDialect(monkeypatch, app, reply="Packaging decision: keep onedir mode for fast sidecar startup.")

    with TestClient(app) as client:
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)})
        cid = client.post("/api/canvases", json={"title": "MemCycle"}).json()["id"]
        ws = app.state.memcanvas.workspace

        # Run and verify a coordination task to produce real evidence
        created = client.post(
            f"/api/canvases/{cid}/tasks",
            json={
                "goal": "Decide packaging layout",
                "items": [
                    {
                        "item_key": "pack_research",
                        "title": "Packaging research",
                        "prompt": "Compare onedir vs onefile",
                        "executor": "codex",

                        "model": "m1",
                    }
                ],
            },
        ).json()
        tid = created["task"]["id"]
        client.post(
            f"/api/tasks/{tid}/confirm",
            json={
                "confirmation_key": "conf_m3b",
                "draft_revision": created["draft"]["revision"],
                "plan_digest": created["plan_digest"],
            },
        )
        # Wait for awaiting_verification and verify
        deadline = time.monotonic() + 5.0
        snap = None
        while time.monotonic() < deadline:
            snap = client.get(f"/api/tasks/{tid}/snapshot").json()
            if snap["items"][0]["status"] == "awaiting_verification":
                break
            time.sleep(0.05)
        assert snap and snap["items"][0]["status"] == "awaiting_verification"
        item = snap["items"][0]
        client.post(f"/api/tasks/{tid}/items/{item['id']}/verify", json={"expected_attempt": 1})

        # Generate 3 candidates: one to ACCEPT, one to REJECT, one to DEFER, plus one claiming an unmerged SHA
        cands = client.post(
            f"/api/tasks/{tid}/memory-candidates/generate",
            json={
                "items": [
                    {
                        "kind": "decision",
                        "title": "Use Onedir Packaging Layout",
                        "content": "ONEDIR_ACCEPTED_FACT: Keep PyInstaller onedir for 291ms cold handshake.",
                        "attempt_id": item["attempt_id"],
                        "source_commit_sha": head_sha,
                        "test_summary": "20 cold starts median 291.5ms",
                    },
                    {
                        "kind": "decision",
                        "title": "Rejected Onefile Idea",
                        "content": "ONEFILE_REJECTED_SECRET_TOKEN · Never use this rejected option.",
                        "attempt_id": item["attempt_id"],
                    },
                    {
                        "kind": "open_question",
                        "title": "Deferred Windows Signing",
                        "content": "DEFERRED_WINDOWS_TOKEN · Evaluate later.",
                        "attempt_id": item["attempt_id"],
                    },
                    {
                        "kind": "constraint",
                        "title": "Unmerged Mainline Claim",
                        "content": "Claims commit not yet on main",
                        "requires_merged_sha": "deadbeef" * 5,
                    },
                ]
            },
        ).json()
        assert len(cands) == 4
        c_accept, c_reject, c_defer, c_unmerged = cands

        # Unmerged mainline claim MUST be blocked on accept!
        rev0 = ws.store.get_canvas(cid).working_rev
        unm = client.post(
            f"/api/canvases/{cid}/memory-candidates/{c_unmerged['id']}/review",
            json={"action": "accept", "expected_rev": rev0},
        )
        assert unm.status_code == 409
        assert unm.json()["detail"]["reason"] == "unmerged_source"

        # Stale expected_rev MUST be blocked!
        stale = client.post(
            f"/api/canvases/{cid}/memory-candidates/{c_accept['id']}/review",
            json={"action": "accept", "expected_rev": rev0 + 99},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["reason"] == "stale_writeback"

        # Accept #1, Reject #2, Defer #3
        acc = client.post(
            f"/api/canvases/{cid}/memory-candidates/{c_accept['id']}/review",
            json={"action": "accept", "expected_rev": rev0},
        )
        assert acc.status_code == 200, acc.text
        acc_node = acc.json()["node"]
        snap_v1 = acc.json()["snapshot_version"]

        # Duplicate accept MUST be rejected!
        dup = client.post(
            f"/api/canvases/{cid}/memory-candidates/{c_accept['id']}/review",
            json={"action": "accept", "expected_rev": acc.json()["working_rev"]},
        )
        assert dup.status_code == 409
        assert dup.json()["detail"]["reason"] == "already_reviewed"

        rej = client.post(
            f"/api/canvases/{cid}/memory-candidates/{c_reject['id']}/review",
            json={"action": "reject", "expected_rev": acc.json()["working_rev"]},
        )
        assert rej.status_code == 200

        defr = client.post(
            f"/api/canvases/{cid}/memory-candidates/{c_defer['id']}/review",
            json={"action": "defer", "expected_rev": acc.json()["working_rev"]},
        )
        assert defr.status_code == 200

        # Also stage a pending MemoryProposal (status='proposed') to verify search/MCP/overview filter it too!
        ws.consolidation.propose_memory(
            "human",
            cid,
            [{"kind": "decision", "title": "Pending Proposal", "content": "PENDING_PROPOSAL_LEAK_GUARD"}],
        )

        # UNIFIED VISIBILITY CHECK (5.6 & 5.7):
        # 1. Search (FTS)
        hits_acc = ws.store.search_working_nodes("ONEDIR_ACCEPTED_FACT", [cid])
        assert len(hits_acc) == 1
        assert ws.store.search_working_nodes("ONEFILE_REJECTED_SECRET_TOKEN", [cid]) == []
        assert ws.store.search_working_nodes("DEFERRED_WINDOWS_TOKEN", [cid]) == []
        assert ws.store.search_working_nodes("PENDING_PROPOSAL_LEAK_GUARD", [cid]) == []

        # 2. Desktop compile
        compiled = client.post(
            f"/api/canvases/{cid}/compile",
            json={"query": "packaging onedir onefile proposal", "token_budget": 2000},
        ).json()
        assert "ONEDIR_ACCEPTED_FACT" in compiled["text"]
        assert "ONEFILE_REJECTED_SECRET_TOKEN" not in compiled["text"]
        assert "DEFERRED_WINDOWS_TOKEN" not in compiled["text"]
        assert "PENDING_PROPOSAL_LEAK_GUARD" not in compiled["text"]

        # 3. MCP server (`memcanvas_compile` & `memcanvas_overview`)
        mcp = MemCanvasMCPServer(ws, actor_id="human", workspace_dir=ws_dir)
        mcp_compiled = mcp.call_tool(
            "memcanvas_compile", {"canvas_id": cid, "query": "packaging onedir onefile proposal"}
        )
        assert "ONEDIR_ACCEPTED_FACT" in mcp_compiled["text"]
        assert "ONEFILE_REJECTED_SECRET_TOKEN" not in mcp_compiled["text"]
        assert "PENDING_PROPOSAL_LEAK_GUARD" not in mcp_compiled["text"]

        mcp_overview = mcp.call_tool("memcanvas_overview", {"canvas_id": cid})
        titles = [n["title"] for n in mcp_overview["nodes"]]
        assert "Use Onedir Packaging Layout" in titles
        assert "Pending Proposal" not in titles
        assert "Rejected Onefile Idea" not in titles

        # 4. Trace provenance back to original run, test summary & commit SHA
        live = ws.store.get_working_node(cid, acc_node["id"])
        assert live.metadata["source_run_id"] == item["run_id"]
        assert live.metadata["source_commit_sha"] == head_sha
        assert "291.5ms" in live.metadata["test_summary"]

        # 5. Update accepted node to v2 -> historical snapshot v1 remains readable & comparable (5.2 & 5.7)
        ws.canvas.upsert_node(
            "human",
            cid,
            expected_rev=ws.store.get_canvas(cid).working_rev,
            node_id=acc_node["id"],
            kind="decision",
            title="Use Onedir Packaging Layout (v2)",
            content="ONEDIR_ACCEPTED_FACT_V2: Updated with warmup cache.",
        )
        cmp = client.get(
            f"/api/canvases/{cid}/memory-version-compare",
            params={"node_id": acc_node["id"], "snapshot_version": snap_v1},
        ).json()
        assert cmp["read_only"] is True
        assert cmp["changed"] is True
        assert "291ms" in cmp["historical"]["content"]
        assert "ONEDIR_ACCEPTED_FACT_V2" in cmp["current"]["content"]


def test_shared_memory_scope_and_reviewed_decision_update(tmp_path: Path, monkeypatch):
    app = create_app(workspace_dir=tmp_path / "ws", workspaces_root=tmp_path, allow_any_workspace=True)
    ScriptedDialect(monkeypatch, app)
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        repo = tmp_path / "repo"
        _init_repo(repo)
        client.post("/api/workspace/bind-repo", json={"repo_root": str(repo)}).raise_for_status()
        cid = client.post("/api/canvases", json={"title": "Desktop"}).json()["id"]
        node, rev = ws.canvas.upsert_node(
            "human", cid, expected_rev=0, kind="decision", title="Startup",
            content="Original decision", progress="verified", source_ref="doc:boot",
            attachments=[Attachment(type="url", uri="https://example.org/document", title="Notes")],
            metadata={"custom": "retain"},
        )
        mod, rev = ws.canvas.upsert_node(
            "human", cid, expected_rev=rev, kind="module", title="Engine",
        )
        edge, rev = ws.canvas.link_nodes(
            "human", cid, expected_rev=rev, src_ref=f"{cid}@HEAD:{node.id}",
            dst_ref=f"{cid}@HEAD:{mod.id}", relation="references",
        )
        ws.store.upsert_view_state(NodeViewState(canvas_id=cid, node_id=node.id, x=20, y=40, pinned_by_user=True))
        api = f"/api/canvases/{cid}"
        task = client.post(api + "/tasks", json={
            "goal": "Review startup",
            "references": [{"kind": "node", "ref": node.id}, {"kind": "node", "ref": f"{cid}@HEAD:{mod.id}"}],
            "items": [{"item_key": "check", "prompt": "Read", "executor": "codex",
                       "model": "m1", "node_refs": [mod.id]}],
        }).json()
        tid = task["task"]["id"]
        assert all(len(n["linked_tasks"]) == 1 for n in client.get(api + "/modules").json()["modules"])
        manifest = pack_item_context(app.state.memcanvas, task["task"], task["draft"]["items"][0], task["draft"])
        assert sorted(n["node_id"] for n in manifest["selected_refs"]) == sorted([node.id, mod.id])
        assert not manifest["omitted_refs"]
        url = f"/api/tasks/{tid}"
        client.post(url + "/confirm", json={
            "confirmation_key": "shared", "draft_revision": task["draft"]["revision"],
            "plan_digest": task["plan_digest"],
        }).raise_for_status()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            item = client.get(url + "/snapshot").json()["items"][0]
            if item["status"] == "awaiting_verification":
                break
            time.sleep(.05)
        client.post(f"{url}/items/{item['id']}/verify", json={"expected_attempt": 1}).raise_for_status()
        candidates = client.post(url + "/memory-candidates/generate", json={"items": [{
            "kind": "decision", "title": "Startup", "content": "Defer repository refresh until startup",
            "applicable_modules": [node.id, mod.id],
        }]})
        assert candidates.is_success, candidates.text
        candidate = candidates.json()[0]
        review = api + f"/memory-candidates/{candidate['id']}/review"
        current = client.get(api + "/memory-version-compare", params={"node_id": node.id}).json()["current"]
        update = dict(action="accept", expected_rev=rev, expected_target_hash=current["hash"],
                      update_decision_id=node.id, title="Startup", kind="decision", content="Updated")
        for bad in ({"expected_target_hash": None}, {"expected_target_hash": "outdated"},
                    {"update_decision_id": mod.id}, {"update_decision_id": "not_in_scope"}, {"kind": "evidence"}):
            assert client.post(review, json={**update, **bad}).status_code == 409
        assert ws.store.get_canvas(cid).working_rev == rev
        assert ws.store.get_canvas(cid).latest_version == 0
        response = client.post(review, json=update)
        assert response.is_success, response.text
        accepted = response.json()
        assert accepted["candidate"]["old_value"] == node.content
        assert accepted["candidate"]["target_node_id"] == node.id
        assert accepted["candidate"]["accepted_node_id"] == node.id
        result = ws.store.get_working_node(cid, node.id)
        assert (result.content, result.kind, result.progress) == ("Updated", "decision", "verified")
        assert result.attachments == node.attachments and result.source_ref == node.source_ref
        assert result.metadata["custom"] == "retain"
        assert ws.store.list_working_edges(cid) == [edge]
        assert ws.store.list_view_states(cid)[0].pinned_by_user
        previous = ws.store.get_snapshot(cid, accepted["snapshot_version"] - 1)
        assert next(n for n in previous.nodes if n.id == node.id).content == node.content
        assert client.post(review, json=update).status_code == 409
        assert all(len(n["linked_tasks"]) == 1 for n in client.get(api + "/modules").json()["modules"])
