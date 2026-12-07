"""End-to-end tests for universal multimodal nodes, attachments, code drift, skills, and APIs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import check_code_ref_drift, compute_code_ref_fingerprint
from memcanvas.runtime.skills import get_skill, list_skills
from memcanvas.runtime.toolsets import build_epistemic_canvas_tools, run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp.server import MemCanvasMCPServer
from memcanvas_server.app import create_app
from memcanvas_server.toolsets import build_desktop_acquisition_tools


def test_universal_nodes_attachments_and_snapshot_roundtrip(tmp_path: Path) -> None:
    src_file = tmp_path / "player.ts"
    src_file.write_text("export function play() {\n  return 'ok';\n}\n", encoding="utf-8")
    digest, excerpt, total = compute_code_ref_fingerprint(src_file, 1, 3)
    assert total == 3
    assert "export function play" in excerpt

    ws = MemCanvasWorkspace(tmp_path / "memcanvas.db")
    cvs = ws.canvas.create_canvas("human", "App Arch", canvas_id="app_arch")

    mod, rev = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=0,
        node_id="m_player",
        kind="module",
        title="Unified Playback Engine",
        progress="building",
    )
    assert mod.kind == "module"
    assert mod.progress == "building"

    art, rev = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=rev,
        node_id="art_code",
        kind="artifact",
        title="player.ts",
        progress="verified",
        attachments=[
            Attachment(
                id="att_player",
                type="code_ref",
                title="player.ts",
                uri=str(src_file),
                line_start=1,
                line_end=3,
                sha256=digest,
                excerpt=excerpt,
            )
        ],
    )
    assert len(art.attachments) == 1
    assert art.attachments[0].sha256 == digest

    # Edge with new universal relation "implements"
    edge, rev = ws.canvas.link_nodes(
        "human",
        cvs.id,
        expected_rev=rev,
        src_ref="app_arch@HEAD:art_code",
        dst_ref="app_arch@HEAD:m_player",
        relation="implements",
        rationale="Core player implementation",
    )
    assert edge.relation == "implements"

    # Snapshot preserves progress & attachments
    snap, _ = ws.store.commit_snapshot(cvs.id, expected_rev=rev, commit_msg="v1")
    snap_nodes = {n.id: n for n in snap.nodes}
    assert snap_nodes["m_player"].progress == "building"
    assert snap_nodes["art_code"].attachments[0].sha256 == digest

    # Compiler surfaces progress and attachment tags
    compiled = ws.compiler.compile("human", cvs.id, query="player.ts", token_budget=1200)
    assert "progress=verified" in compiled.text
    assert "att:code_ref=" in compiled.text
    ws.close()


def test_legacy_sqlite_migration_adds_progress_and_attachments(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE canvases (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            working_rev INTEGER NOT NULL DEFAULT 0, latest_version INTEGER NOT NULL DEFAULT 0,
            owner_scope TEXT NOT NULL DEFAULT 'default',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE working_nodes (
            canvas_id TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '', source_ref TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (canvas_id, id)
        );
        CREATE TABLE snapshot_nodes (
            canvas_id TEXT NOT NULL, version INTEGER NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL,
            title TEXT NOT NULL, content TEXT NOT NULL DEFAULT '', source_ref TEXT,
            status TEXT NOT NULL DEFAULT 'active', metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (canvas_id, version, id)
        );
        """
    )
    conn.commit()
    conn.close()

    ws = MemCanvasWorkspace(db_path)
    cvs = ws.canvas.create_canvas("human", "Migrated", canvas_id="mig")
    node, _ = ws.canvas.upsert_node(
        "human",
        cvs.id,
        expected_rev=0,
        kind="artifact",
        title="Chart",
        progress="verified",
        attachments=[Attachment(type="image", title="fig1.png", uri="artifacts/fig1.png")],
    )
    loaded = ws.store.get_working_node(cvs.id, node.id)
    assert loaded.progress == "verified"
    assert loaded.attachments[0].uri == "artifacts/fig1.png"
    ws.close()


def test_code_ref_drift_detection_and_mcp_mutate_attachments(tmp_path: Path) -> None:
    script = tmp_path / "train.py"
    script.write_text("lr = 1e-4\nepochs = 3\n", encoding="utf-8")

    mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path)
    res = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "exp_ablation",
            "create_canvas_title": "Ablation Experiments",
            "upsert_nodes": [
                {
                    "temp_id": "$code",
                    "kind": "artifact",
                    "title": "train.py",
                    "progress": "verified",
                    "attachments": [
                        {
                            "type": "code_ref",
                            "title": "train.py",
                            "uri": str(script),
                            "line_start": 1,
                            "line_end": 2,
                        }
                    ],
                },
                {
                    "temp_id": "$plot",
                    "kind": "artifact",
                    "title": "ablation_curve.png",
                    "progress": "verified",
                    "attachments": [
                        {
                            "type": "image",
                            "title": "ablation_curve.png",
                            "uri": "artifacts/ablation_curve.png",
                        }
                    ],
                },
            ],
            "link_edges": [
                {
                    "src": "$plot",
                    "dst": "$code",
                    "relation": "depends_on",
                    "rationale": "Curve is generated from train.py hyperparameters",
                }
            ],
        },
    )
    code_node_id = res["temp_id_map"]["$code"]
    lint_ok = run_epistemic_lint(mcp.workspace, "mcp_agent", "exp_ablation", base_dir=tmp_path)
    assert lint_ok["stale_artifact_node_ids"] == []

    # Modify script on disk -> triggers STALE_CODE_REF!
    script.write_text("lr = 5e-4\nepochs = 10\n", encoding="utf-8")
    lint_stale = run_epistemic_lint(mcp.workspace, "mcp_agent", "exp_ablation", base_dir=tmp_path)
    assert code_node_id in lint_stale["stale_artifact_node_ids"]
    assert any(f["code"] == "STALE_CODE_REF" for f in lint_stale["findings"])

    # Trace impact immediately flags the downstream experiment curve artifact!
    impact = mcp.call_tool(
        "memcanvas_trace_impact",
        {"canvas_id": "exp_ablation", "node_id": code_node_id},
    )
    assert res["temp_id_map"]["$plot"] in impact["affected_node_ids"]

    # Remove file on disk -> triggers MISSING_CODE_REF
    script.unlink()
    node = mcp.workspace.store.get_working_node("exp_ablation", code_node_id)
    assert check_code_ref_drift(node.attachments[0], base_dir=tmp_path)["status"] == "missing"
    mcp.workspace.close()


def test_composable_skills_builtin_and_workspace_custom(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "mobile-release.md").write_text(
        "# Mobile Release Checklist\n"
        "Custom workspace playbook for iOS/Android releases.\n"
        "- Sign build\n",
        encoding="utf-8",
    )

    skills = list_skills(tmp_path)
    ids = {s.id for s in skills}
    assert {"progressive-engineering", "research-experiment", "general-project"} <= ids
    assert "ws:mobile-release" in ids

    custom = get_skill("ws:mobile-release", tmp_path)
    assert custom is not None
    assert custom.name == "Mobile Release Checklist"
    assert custom.source == "workspace"


def test_server_artifacts_upload_preview_code_lint_and_media_demo(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    with TestClient(app) as client:
        # 1. Seed multimodal media app demo
        seeded = client.post("/api/demo/seed?template=media_app").json()
        assert seeded["default_canvas_id"] == "media_app_arch"

        # 3. List and serve seeded hosted artifacts (SVG + HTML + TS)
        artifacts = client.get("/api/artifacts").json()
        names = {a["name"] for a in artifacts}
        expected_names = {
            "player_ui_mockup.svg",
            "mini_player_preview.html",
            "playback_controller.ts",
        }
        assert expected_names <= names

        svg_resp = client.get("/api/artifacts/raw/player_ui_mockup.svg")
        assert svg_resp.status_code == 200
        assert "<svg" in svg_resp.text

        html_resp = client.get("/api/artifacts/raw/mini_player_preview.html")
        assert html_resp.status_code == 200
        assert "sandbox" in html_resp.headers.get("content-security-policy", "")

        # 4. Path traversal rejected
        assert client.get("/api/artifacts/raw/../../etc/passwd").status_code == 404

        # 5. Upload a new artifact and attach it to a node
        upload = client.post(
            "/api/artifacts/upload",
            files={"file": ("wireframe.svg", b"<svg></svg>", "image/svg+xml")},
        ).json()
        assert upload["type"] == "image"
        assert upload["uri"].startswith("artifacts/")

        arch = client.get("/api/canvases/media_app_arch").json()
        rev = arch["canvas"]["working_rev"]
        attached = client.post(
            "/api/canvases/media_app_arch/nodes/m_ui_layer/attachments",
            json={
                "expected_rev": rev,
                "attachment": {
                    "type": "image",
                    "title": "wireframe.svg",
                    "uri": upload["uri"],
                    "mime_type": upload["mime_type"],
                    "sha256": upload["sha256"],
                },
            },
        ).json()
        att_id = attached["attachment"]["id"]
        assert any(a["id"] == att_id for a in attached["node"]["attachments"])

        # 6. Detach works cleanly
        detached = client.delete(
            f"/api/canvases/media_app_arch/nodes/m_ui_layer/attachments/{att_id}",
            params={"expected_rev": attached["working_rev"]},
        ).json()
        assert not any(a["id"] == att_id for a in detached["node"]["attachments"])

        # 7. Code preview & drift detection on playback_controller.ts
        eng = client.get("/api/canvases/media_playback_engine").json()
        code_node = next(n for n in eng["nodes"] if n["id"] == "n_code_controller")
        code_att = code_node["attachments"][0]
        preview = client.post(
            "/api/attachments/code-preview",
            json={
                "uri": code_att["uri"],
                "line_start": code_att["line_start"],
                "line_end": code_att["line_end"],
                "expected_sha256": code_att["sha256"],
            },
        ).json()
        assert preview["exists"] is True
        assert preview["drift_status"] == "ok"
        assert "UnifiedPlaybackController" in preview["content"]

        # Mutate the source file -> live lint endpoint catches STALE_CODE_REF!
        (tmp_path / "artifacts" / "playback_controller.ts").write_text(
            "// edited on disk\nexport class UnifiedPlaybackController {}\n",
            encoding="utf-8",
        )
        lint = client.get("/api/canvases/media_playback_engine/lint").json()
        assert "n_code_controller" in lint["stale_artifact_node_ids"]
        assert any(f["code"] == "STALE_CODE_REF" for f in lint["findings"])

        state = app.state.memcanvas
        tools = {t.spec.name: t for t in build_desktop_acquisition_tools(state)}
        assert "search_github" in tools
        assert "attach_artifact" not in tools
        epistemic_tools = {t.spec.name: t for t in build_epistemic_canvas_tools(state.workspace)}
        canvas_id, node_id = "media_app_arch", "m_cache_sync"
        uri = "artifacts/cache_monitor.html"
        (tmp_path / uri).write_text("<html><h1>Cache Monitor</h1></html>")
        original = next(
            n for n in state.workspace.store.list_working_nodes(canvas_id) if n.id == node_id
        )
        res = epistemic_tools["mutate_graph"].handler(
            "human",
            {
                "canvas_id": canvas_id,
                "upsert_nodes": [{
                    "node_id": node_id,
                    "attachments": [{"type": "html", "title": "缓存状态监控原型", "uri": uri}],
                }],
            },
        )
        assert res["updated_node_ids"] == [node_id]
        updated = next(
            n for n in state.workspace.store.list_working_nodes(canvas_id) if n.id == node_id
        )
        assert updated.attachments[0].uri == uri
        assert (updated.kind, updated.title, updated.content) == (
            original.kind, original.title, original.content
        )


def test_search_github_auth_cache_relaxation_and_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    from memcanvas_server.app import create_app
    from memcanvas_server.toolsets import (
        _clear_github_search_caches,
        build_desktop_acquisition_tools,
        search_github_repositories,
    )

    _clear_github_search_caches()
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_test_token_123")

    seen_calls: list[tuple[str, str | None]] = []

    def _fake_get(url: str, *, params: dict, headers: dict, timeout: float) -> httpx.Response:
        q = str(params["q"])
        seen_calls.append((q, headers.get("Authorization")))
        req = httpx.Request("GET", url, params=params, headers=headers)
        # Long natural-language query returns empty -> automatic relaxation retries concise terms
        if len(q.split()) > 4:
            return httpx.Response(200, request=req, json={"items": []})
        if "rate-limit-me" in q:
            return httpx.Response(
                403,
                request=req,
                headers={"X-RateLimit-Remaining": "0", "Retry-After": "42"},
                json={"message": "API rate limit exceeded"},
            )
        return httpx.Response(
            200,
            request=req,
            json={
                "items": [
                    {
                        "full_name": "shaka-project/shaka-player",
                        "html_url": "https://github.com/shaka-project/shaka-player",
                        "description": "JavaScript player library / DASH & HLS client / MSE-EME",
                        "stargazers_count": 9000,
                        "language": "JavaScript",
                        "topics": ["hls", "drm"],
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "get", _fake_get)

    # 1. Verbose query relaxes automatically and sends Bearer token
    repos = search_github_repositories(
        "video streaming app architecture Flutter HLS player offline download",
        max_results=3,
    )
    assert len(repos) == 1
    assert repos[0]["full_name"] == "shaka-project/shaka-player"
    assert len(seen_calls) == 2
    assert seen_calls[0][1] == "Bearer ghp_test_token_123"
    assert len(seen_calls[1][0].split()) <= 3

    # 2. Second identical query hits TTL cache with 0 additional HTTP requests
    cached_repos = search_github_repositories(
        "video streaming app architecture Flutter HLS player offline download",
        max_results=3,
    )
    assert cached_repos == repos
    assert len(seen_calls) == 2

    # 3. Rate-limited response is returned gracefully by tool handler without raising 403 crash
    app = create_app(tmp_path)
    tools = {t.spec.name: t for t in build_desktop_acquisition_tools(app.state.memcanvas)}
    out = tools["search_github"].handler("human", {"query": "rate-limit-me", "max_results": 3})
    assert out["repositories"] == []
    assert out["rate_limited"] is True
    assert out["retry_after_seconds"] == 42
    assert "rate limit" in out["hint"].lower()
    _clear_github_search_caches()


def test_async_runtime_synthesizes_final_answer_when_budget_exhausted(tmp_path: Path) -> None:
    import asyncio

    from memcanvas.backends import MemCanvasBackend
    from memcanvas.runtime.async_runtime import AsyncAgentRuntime
    from memcanvas.runtime.llm import LLMResponse, ToolCall
    from memcanvas.runtime.protocol import TaskState
    from memcanvas.workspace import MemCanvasWorkspace

    ws = MemCanvasWorkspace(tmp_path / "budget_synth.db")
    cvs = ws.canvas.create_canvas("human", "Arch Canvas", canvas_id="arch_synth")
    ws.scope.grant("human", cvs.id, "admin")
    backend = MemCanvasBackend(ws)

    class _ScriptedBudgetProvider:
        model = "fake-synth"

        def __init__(self) -> None:
            self.calls = 0

        def generate(self, messages, tools):
            self.calls += 1
            if self.calls == 1:
                assert len(tools) > 0
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="tc_1",
                            name="get_canvas_overview",
                            arguments={"canvas_id": "arch_synth"},
                        )
                    ],
                    prompt_tokens=600,
                    completion_tokens=40,
                )
            # Synthesis call must disable tools so it always yields a textual summary
            assert tools == []
            return LLMResponse(
                content="基于已读取的画布概览，建议拆分为播放内核、缓存同步与界面层。",
                tool_calls=[],
                prompt_tokens=300,
                completion_tokens=60,
            )

    async def _run():
        rt = AsyncAgentRuntime(backend, _ScriptedBudgetProvider())
        final_res = None
        async for ev in rt.run_task_stream(
            run_id="run_synth_1",
            agent_id="human",
            task_state=TaskState(task_id="t1", canvas_id="arch_synth", query="规划架构"),
            task_prompt="规划架构",
            max_steps=4,
            max_total_tokens=500,
        ):
            if ev.event_type == "run.completed":
                final_res = ev.payload["result"]
        return final_res

    result = asyncio.run(_run())
    assert result is not None
    assert result["terminated_reason"] == "token_budget_exceeded"
    assert "播放内核" in result["final_answer"]


def test_mutate_graph_atomic_rollback_and_dedup(tmp_path: Path) -> None:
    ws = MemCanvasWorkspace(tmp_path / "atomic_graph.db")
    cvs = ws.canvas.create_canvas("human", "Atomic Canvas", canvas_id="atomic_cvs")
    ws.scope.grant("human", cvs.id, "admin")
    tools = {t.spec.name: t for t in build_epistemic_canvas_tools(ws)}
    mutate = tools["mutate_graph"].handler

    from pydantic import ValidationError

    # 1. Invalid edge relation must roll back entire batch: 0 nodes persisted, rev stays 0
    with pytest.raises(ValidationError):
        mutate(
            "human",
            {
                "canvas_id": cvs.id,
                "expected_rev": 0,
                "upsert_nodes": [
                    {"temp_id": "$m1", "kind": "module", "title": "播放网关"},
                ],
                "link_edges": [
                    {"src": "$m1", "dst": "$m1", "relation": "not_a_real_relation"},
                ],
            },
        )
    assert ws.canvas.get_canvas("human", cvs.id).working_rev == 0
    assert ws.canvas.list_working_nodes("human", cvs.id) == []

    # 2. Tolerant temp_id lookup ('$dec_1' referenced as 'dec_1') commits atomically in 1 rev
    out = mutate(
        "human",
        {
            "canvas_id": cvs.id,
            "expected_rev": 0,
            "upsert_nodes": [
                {"temp_id": "$m_gw", "kind": "module", "title": "播放网关"},
                {"temp_id": "$dec_1", "kind": "decision", "title": "采用 HLS 分片"},
            ],
            "link_edges": [
                {"src": "dec_1", "dst": "$m_gw", "relation": "implements"},
            ],
        },
    )
    assert out["working_rev"] == 1
    assert len(out["node_ids"]) == 2
    assert len(out["edge_ids"]) == 1

    # 3. Retrying same (kind, title) without node_id updates idempotently instead of duplicating
    out2 = mutate(
        "human",
        {
            "canvas_id": cvs.id,
            "expected_rev": 1,
            "upsert_nodes": [
                {"kind": "module", "title": "播放网关", "content": "补充说明"},
            ],
        },
    )
    active = [n for n in ws.canvas.list_working_nodes("human", cvs.id) if n.status != "archived"]
    assert len(active) == 2
    assert out2["updated_node_ids"] == [out["temp_id_map"]["$m_gw"]]


def test_async_runtime_ask_user_and_approve_all_in_run(tmp_path: Path) -> None:
    import asyncio

    from memcanvas.backends import MemCanvasBackend
    from memcanvas.runtime import (
        AsyncAgentRuntime,
        ComposableBackend,
        HITLDecision,
        LLMResponse,
        TaskState,
        ToolCall,
        UserQuestionResponse,
    )

    ws = MemCanvasWorkspace(tmp_path / "ask_user.db")
    cvs = ws.canvas.create_canvas("human", "Plan Canvas", canvas_id="plan_cvs")
    ws.scope.grant("human", cvs.id, "admin")
    app = create_app(tmp_path / "server_ws")
    backend = ComposableBackend(
        MemCanvasBackend(ws),
        extra_tools=[
            *build_epistemic_canvas_tools(ws),
            *build_desktop_acquisition_tools(app.state.memcanvas),
        ],
    )

    class _InteractiveProvider:
        model = "fake-interactive"

        def __init__(self) -> None:
            self.step = 0

        def generate(self, messages, tools):
            self.step += 1
            if self.step == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="q1",
                            name="ask_user",
                            arguments={
                                "questions": [
                                    {
                                        "question": "优先支持的平台？",
                                        "options": [
                                            {"label": "iOS + Android", "recommended": True},
                                            {"label": "Web PWA"},
                                        ],
                                    }
                                ]
                            },
                        )
                    ],
                )
            if self.step == 2:
                # Two mutating writes in one turn: first approves all in run, second auto-runs
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="m1",
                            name="mutate_graph",
                            arguments={
                                "canvas_id": cvs.id,
                                "upsert_nodes": [{"kind": "module", "title": "移动端播放器"}],
                            },
                        ),
                        ToolCall(
                            id="m2",
                            name="mutate_graph",
                            arguments={
                                "canvas_id": cvs.id,
                                "upsert_nodes": [{"kind": "module", "title": "离线下载器"}],
                            },
                        ),
                    ],
                )
            return LLMResponse(
                content="已按你的选择（iOS + Android）创建 2 个模块。",
                tool_calls=[],
            )

    async def _run():
        rt = AsyncAgentRuntime(backend, _InteractiveProvider())
        approval_prompts = 0
        question_events = []

        async def _on_approve(approval_id: str, call: ToolCall) -> HITLDecision:
            nonlocal approval_prompts
            approval_prompts += 1
            return HITLDecision(
                approval_id=approval_id, approved=True, approve_all_in_run=True
            )

        async def _on_question(question_id: str, call: ToolCall) -> UserQuestionResponse:
            return UserQuestionResponse(
                question_id=question_id,
                answers=[{"question": "优先支持的平台？", "selected": ["iOS + Android"]}],
            )

        final_res = None
        async for ev in rt.run_task_stream(
            run_id="run_q1",
            agent_id="human",
            task_state=TaskState(task_id="t1", canvas_id=cvs.id, query="规划平台"),
            task_prompt="规划平台",
            require_approval_for=frozenset({"mutate_graph"}),
            approval_handler=_on_approve,
            question_handler=_on_question,
        ):
            if ev.event_type == "tool.question_required":
                question_events.append(ev.payload)
            if ev.event_type == "run.completed":
                final_res = ev.payload["result"]
        return final_res, approval_prompts, question_events

    res, approval_prompts, q_events = asyncio.run(_run())
    assert len(q_events) == 1
    assert q_events[0]["questions"][0]["question"] == "优先支持的平台？"
    assert approval_prompts == 1  # Second mutate_graph auto-approved by approve_all_in_run!
    assert res is not None
    assert "iOS + Android" in res["final_answer"]
    active = [n for n in ws.canvas.list_working_nodes("human", cvs.id) if n.status != "archived"]
    assert {n.title for n in active} == {"移动端播放器", "离线下载器"}


def test_subcanvas_pack_and_import_ergonomics_without_expected_rev(tmp_path: Path) -> None:
    from memcanvas.backends import MemCanvasBackend
    from memcanvas.runtime import ComposableBackend

    ws = MemCanvasWorkspace(tmp_path / "pack_ergo.db")
    parent = ws.canvas.create_canvas("human", "App Root", canvas_id="app_root")
    ws.scope.grant("human", parent.id, "admin")
    backend = ComposableBackend(
        MemCanvasBackend(ws),
        extra_tools=build_epistemic_canvas_tools(ws),
    )

    # 1. Agent creates a sub-canvas for a subsystem
    res_create = backend.execute_tool(
        "human",
        "create_canvas",
        {"title": "离线缓存网关子系统", "description": "独立子架构"},
    )
    assert res_create.ok
    sub_id = res_create.data["canvas_id"]

    # 2. Agent populates the sub-canvas via mutate_graph
    res_mut = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": sub_id,
            "upsert_nodes": [
                {"temp_id": "$m1", "kind": "module", "title": "分片预加载调度器"},
                {"temp_id": "$d1", "kind": "decision", "title": "仅在 Wi-Fi 下预取下一集"},
            ],
            "link_edges": [
                {"src": "$d1", "dst": "$m1", "relation": "implements"},
            ],
        },
    )
    assert res_mut.ok

    # 3. Agent packs the sub-canvas WITHOUT expected_rev and with concise string claims/caveats
    res_pack = backend.execute_tool(
        "human",
        "pack_canvas",
        {
            "canvas_id": sub_id,
            "contract": {
                "purpose": "封装离线缓存与分段预取策略",
                "key_claims": ["支持按剧集配额清理"],
                "caveats_and_assumptions": ["需遵循 iOS 后台保活配额限制"],
            },
        },
    )
    assert res_pack.ok, res_pack.error
    cap_id = res_pack.data["capsule_id"]

    # 4. Agent imports the Capsule into parent canvas WITHOUT expected_rev
    res_imp = backend.execute_tool(
        "human",
        "import_capsule",
        {"target_canvas_id": parent.id, "capsule_id": cap_id},
    )
    assert res_imp.ok, res_imp.error
    parent_nodes = ws.canvas.list_working_nodes("human", parent.id)
    assert any(
        n.id == res_imp.data["node_id"] and n.kind == "capsule"
        for n in parent_nodes
    )


def test_multi_turn_agent_conversation_memory_and_reset(tmp_path: Path) -> None:
    import asyncio

    from memcanvas.runtime.llm import LLMResponse

    app = create_app(tmp_path)
    state = app.state.memcanvas
    cvs = state.workspace.canvas.create_canvas("human", "Memory Canvas", canvas_id="mem_cvs")
    state.workspace.scope.grant("human", cvs.id, "admin")

    seen_histories: list[list[tuple[str, str]]] = []

    class _TurnAwareProvider:
        model = "fake-memory"

        def __init__(self, reply: str) -> None:
            self.reply = reply

        def generate(self, messages, tools):
            seen_histories.append([(m.role, m.content) for m in messages if m.role != "system"])
            return LLMResponse(content=self.reply, tool_calls=[])

    async def _run_turn(prompt: str, reply: str, *, history_since: str | None = None) -> None:
        run_id = state.run_manager.start_run(
            canvas_id=cvs.id,
            actor_id="human",
            prompt=prompt,
            model="fake-memory",
            history_since=history_since,
            provider_override=_TurnAwareProvider(reply),
        )
        async for _ in state.run_manager.subscribe(run_id):
            pass

    async def _scenario() -> None:
        # Turn 1: Agent outputs two candidate proposals
        await _run_turn(
            "给我两个播放网关方案",
            "方案 A：直接走 AVPlayer 本地代理。\n方案 B：Rust 统一分片代理服务。",
        )
        # Turn 2: User selects one without repeating details -> Turn 2 sees Turn 1 prompt + answer!
        await _run_turn("选方案 B，直接按它设计", "好的，已记住你选择了方案 B（Rust 分片代理）。")
        # Turn 3: With fresh history_since in the future -> prior turns are excluded cleanly
        await _run_turn(
            "开启新话题",
            "这是新对话。",
            history_since="2099-01-01T00:00:00+00:00",
        )

    asyncio.run(_scenario())

    # Turn 1 saw only user prompt
    assert seen_histories[0] == [("user", "给我两个播放网关方案")]
    # Turn 2 saw Turn 1 user + Turn 1 assistant (with Scheme A/B) + Turn 2 user!
    assert seen_histories[1][0] == ("user", "给我两个播放网关方案")
    assert seen_histories[1][1][0] == "assistant"
    assert "方案 B：Rust 统一分片代理服务" in seen_histories[1][1][1]
    assert seen_histories[1][2] == ("user", "选方案 B，直接按它设计")
    # Turn 3 reset cleanly
    assert seen_histories[2] == [("user", "开启新话题")]


def test_context_system_prefix_pruning_pin_focus_compaction_and_memory(tmp_path: Path) -> None:
    import asyncio
    import json

    from memcanvas.domain.models import NodeViewState
    from memcanvas.runtime.async_runtime import _prune_tool_messages
    from memcanvas.runtime.llm import ChatMessage, LLMResponse
    from memcanvas.storage.run_repo import AgentRunRecord

    # 1. Verify Tool Output Pruning preserves protect window, errors, and ask_user
    long_payload = json.dumps(
        {"ok": True, "data": {"repositories": [{"full_name": "a/b", "blob": "x" * 1600}]}}
    )
    ask_payload = json.dumps(
        {"ok": True, "data": {"answers": [{"selected": ["iOS"]}], "blob": "y" * 1400}}
    )
    msgs = [
        ChatMessage(role="user", content="start"),
        ChatMessage(role="tool", name="search_github", tool_call_id="c1", content=long_payload),
        ChatMessage(
            role="tool",
            name="search_github",
            tool_call_id="c2",
            content=json.dumps({"ok": False, "error": {"message": "403 rate limit"}}),
        ),
        ChatMessage(
            role="tool",
            name="ask_user",
            tool_call_id="c3",
            content=ask_payload,
        ),
        ChatMessage(role="tool", name="inspect", tool_call_id="c4", content=long_payload),
        ChatMessage(role="tool", name="inspect", tool_call_id="c5", content=long_payload),
        ChatMessage(role="tool", name="inspect", tool_call_id="c6", content=long_payload),
        ChatMessage(role="tool", name="inspect", tool_call_id="c7", content=long_payload),
    ]
    pruned = _prune_tool_messages(msgs, protect_last_messages=4, protect_tokens=1600)
    assert pruned[1].content.startswith("[pruned search_github output: 1 repos (a/b)")
    assert "403 rate limit" in pruned[2].content  # Errors are never pruned
    assert "y" * 100 in pruned[3].content  # ask_user is never pruned
    assert pruned[-1].content == long_payload  # Protect window intact

    # 2. Verify Pin & Focus boosts inside ContextCompiler
    app = create_app(tmp_path)
    state = app.state.memcanvas
    ws = state.workspace
    cvs = ws.canvas.create_canvas("human", "Context Budget Test", canvas_id="ctx_budget")
    ws.scope.grant("human", cvs.id, "admin")
    rev = 0
    for idx in range(7):
        _, rev = ws.canvas.upsert_node(
            "human",
            cvs.id,
            expected_rev=rev,
            node_id=f"n_{idx}",
            kind="evidence" if idx == 6 else "module",
            title=f"模块 {idx} 长标题补充描述上下文占用",
            content="详细说明内容 " * 14,
        )
    # Pin lowest-priority node n_6 into permanent context via view_state
    ws.store.upsert_view_state(
        NodeViewState(canvas_id=cvs.id, node_id="n_6", x=10, y=10, pinned_to_context=True)
    )
    compiled = ws.compiler.compile(
        "human",
        cvs.id,
        query="无关查询词",
        token_budget=260,
        focused_node_ids=["n_5"],
    )
    assert f"{cvs.id}@HEAD:n_6" in compiled.included_refs
    assert "[PINNED]" in compiled.text
    assert f"{cvs.id}@HEAD:n_5" in compiled.included_refs
    assert "[FOCUSED]" in compiled.text

    # 3. Verify remember_preference (MEMORY.md) + Session Compaction across 5+ runs
    tools = {t.spec.name: t for t in build_desktop_acquisition_tools(state)}
    mem_res = tools["remember_preference"].handler(
        "human",
        {"category": "TechStack", "note": "音视频端优先 Swift + Kotlin 原生桥接"},
    )
    assert mem_res["saved"] is True

    # Seed 5 completed turns in one session, then run turn 6 -> triggers compaction of oldest 2!
    sess = ws.runs.create_session("sess_comp_1", cvs.id, title="Architecture session")
    for turn in range(1, 6):
        ws.runs.create_run(
            AgentRunRecord(
                id=f"run_old_{turn}",
                canvas_id=cvs.id,
                session_id=sess.id,
                actor_id="human",
                model="fake-comp",
                prompt=f"第 {turn} 轮问题",
                status="completed",
                final_answer=f"方案 A：轻量方案 {turn}\n方案 B：Rust 核心方案 {turn}",
                traces=[
                    {
                        "step": 1,
                        "compiled_tokens": 100,
                        "tool_calls": [
                            {
                                "name": "ask_user",
                                "ok": True,
                                "args": {},
                                "summary": {
                                    "answers": [
                                        {"question": f"Q{turn}", "selected": [f"方案 B{turn}"]}
                                    ]
                                },
                            }
                        ],
                    }
                ],
                created_at=f"2026-12-06T12:00:0{turn}+00:00",
                finished_at=f"2026-12-06T12:00:1{turn}+00:00",
            )
        )

    captured_msgs: list[tuple[str, str]] = []

    class _InspectorProvider:
        model = "fake-comp"

        def generate(self, messages, tools):
            captured_msgs.extend((m.role, m.content) for m in messages)
            return LLMResponse(content="已承接上下文与记忆偏好。", tool_calls=[])

    async def _run_sixth() -> None:
        rid = state.run_manager.start_run(
            canvas_id=cvs.id,
            actor_id="human",
            prompt="按之前说的继续",
            model="fake-comp",
            session_id=sess.id,
            focused_node_id="n_5",
            provider_override=_InspectorProvider(),
        )
        async for _ in state.run_manager.subscribe(rid):
            pass

    asyncio.run(_run_sixth())

    updated_sess = ws.runs.get_session(sess.id)
    assert updated_sess.compacted_until_run_id == "run_old_2"
    assert "方案 B1" in updated_sess.compacted_summary
    # Verify Prompt-Cache-friendly message ordering:
    # index 0 = immutable system prompt + Persistent Workspace Memory
    assert captured_msgs[0][0] == "system"
    assert "Swift + Kotlin 原生桥接" in captured_msgs[0][1]
    # index 1 = compacted summary of earlier turns
    assert captured_msgs[1][0] == "system"
    assert "Compacted Earlier Conversation Summary" in captured_msgs[1][1]
    # dynamic canvas working memory comes AFTER prior conversation turns (just before user prompt)
    assert captured_msgs[-2][0] == "system"
    assert "[PINNED]" in captured_msgs[-2][1]
    assert captured_msgs[-1] == ("user", "按之前说的继续")


def test_edge_dedup_self_loop_archived_endpoint_and_dag_cycle_prevention(tmp_path: Path) -> None:
    from memcanvas.backends import MemCanvasBackend
    from memcanvas.domain.errors import InvalidReferenceError
    from memcanvas.domain.models import Edge, NodeRef
    from memcanvas.runtime import ComposableBackend

    ws = MemCanvasWorkspace(tmp_path / "edge_integrity.db")
    cvs = ws.canvas.create_canvas("human", "Edge Integrity Canvas", canvas_id="edge_cvs")
    ws.scope.grant("human", cvs.id, "admin")
    backend = ComposableBackend(
        MemCanvasBackend(ws),
        extra_tools=build_epistemic_canvas_tools(ws),
    )

    # 1. Intra-batch duplicate edge + repeat call edge reuse same edge_id (no duplicate edges)
    res1 = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [
                {"node_id": "n_a", "kind": "module", "title": "Core Player"},
                {"node_id": "n_b", "kind": "module", "title": "Decoder"},
                {"node_id": "n_c", "kind": "reference", "title": "FFmpeg Spec"},
            ],
            "link_edges": [
                {"src": "n_a", "dst": "n_b", "relation": "depends_on", "rationale": "first"},
                {"src": "n_a", "dst": "n_b", "relation": "depends_on", "rationale": "second"},
                {"src": "n_b", "dst": "n_c", "relation": "references", "rationale": "ref 1"},
            ],
        },
    )
    assert res1.ok, res1.error
    edges_after_1 = ws.canvas.list_working_edges("human", cvs.id)
    assert len(edges_after_1) == 2

    res2 = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [],
            "link_edges": [
                {"src": "n_a", "dst": "n_b", "relation": "depends_on", "rationale": "updated"}
            ],
        },
    )
    assert res2.ok, res2.error
    edges_after_2 = ws.canvas.list_working_edges("human", cvs.id)
    assert len(edges_after_2) == 2
    assert any(e.rationale == "updated" for e in edges_after_2)

    # 2. Self-loop rejected
    rev_now = ws.canvas.get_canvas("human", cvs.id).working_rev
    with pytest.raises(InvalidReferenceError, match="Self-loop"):
        ws.canvas.link_nodes(
            "human",
            cvs.id,
            src_ref=f"{cvs.id}@HEAD:n_a",
            dst_ref=f"{cvs.id}@HEAD:n_a",
            relation="depends_on",
            expected_rev=rev_now,
        )

    # 3. 2-node and 3-node cycles on DAG relations rejected atomically (no partial node/edge commit)
    res_cycle2 = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [{"node_id": "n_temp", "kind": "module", "title": "Should Rollback"}],
            "link_edges": [{"src": "n_b", "dst": "n_a", "relation": "implements"}],
        },
    )
    assert not res_cycle2.ok
    err_cycle2 = json.dumps(res_cycle2.error, ensure_ascii=False).lower()
    assert "cycle" in err_cycle2
    assert "decoder" in err_cycle2
    assert "implements" in err_cycle2
    assert not any(n.id == "n_temp" for n in ws.canvas.list_working_nodes("human", cvs.id))

    res_d = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [{"node_id": "n_d", "kind": "module", "title": "Audio Sink"}],
            "link_edges": [{"src": "n_b", "dst": "n_d", "relation": "depends_on"}],
        },
    )
    assert res_d.ok, res_d.error

    res_cycle3 = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [],
            "link_edges": [{"src": "n_d", "dst": "n_a", "relation": "supersedes"}],
        },
    )
    assert not res_cycle3.ok
    assert "cycle" in json.dumps(res_cycle3.error).lower()

    # Bidirectional non-DAG relations (references/cites) remain allowed
    res_ref = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [],
            "link_edges": [{"src": "n_c", "dst": "n_b", "relation": "references"}],
        },
    )
    assert res_ref.ok, res_ref.error

    # 4. Archiving n_d cleans up its active edge; linking to archived node is rejected
    res_arch = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "archive_node_ids": ["n_d"],
            "link_edges": [],
        },
    )
    assert res_arch.ok, res_arch.error
    active_edges = [
        e for e in ws.canvas.list_working_edges("human", cvs.id) if e.status == "active"
    ]
    assert all("n_d" not in e.src_ref and "n_d" not in e.dst_ref for e in active_edges)

    res_link_arch = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [],
            "link_edges": [{"src": "n_a", "dst": "n_d", "relation": "depends_on"}],
        },
    )
    assert not res_link_arch.ok
    assert "archived" in json.dumps(res_link_arch.error).lower()

    # 5. Epistemic lint flags legacy duplicate/cyclic edges if bypassed straight into store
    cur_rev = ws.canvas.get_canvas("human", cvs.id).working_rev
    ws.store.upsert_working_edge(
        Edge(
            id="e_legacy_dup",
            canvas_id=cvs.id,
            src_ref=NodeRef(canvas_id=cvs.id, node_id="n_a").to_uri(),
            dst_ref=NodeRef(canvas_id=cvs.id, node_id="n_b").to_uri(),
            relation="depends_on",
        ),
        cur_rev,
    )
    cur_rev = ws.canvas.get_canvas("human", cvs.id).working_rev
    ws.store.upsert_working_edge(
        Edge(
            id="e_legacy_cyc",
            canvas_id=cvs.id,
            src_ref=NodeRef(canvas_id=cvs.id, node_id="n_b").to_uri(),
            dst_ref=NodeRef(canvas_id=cvs.id, node_id="n_a").to_uri(),
            relation="depends_on",
        ),
        cur_rev,
    )
    lint_res = run_epistemic_lint(ws, "human", cvs.id)
    codes = {f["code"] for f in lint_res["findings"]}
    assert "DUPLICATE_EDGE" in codes
    assert "DEPENDENCY_CYCLE" in codes


def test_canvas_compaction_detection_advisory_and_atomic_subcanvas_fold(tmp_path: Path) -> None:
    from memcanvas.backends import MemCanvasBackend
    from memcanvas.runtime import ComposableBackend

    app = create_app(tmp_path)
    state = app.state.memcanvas
    ws = state.workspace
    cvs = ws.canvas.create_canvas("human", "Dense App Architecture", canvas_id="dense_cvs")
    ws.scope.grant("human", cvs.id, "admin")
    backend = ComposableBackend(
        MemCanvasBackend(ws),
        extra_tools=build_epistemic_canvas_tools(ws),
    )

    # Populate 10 flat nodes with two natural clusters + cross-boundary edges
    res = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": cvs.id,
            "upsert_nodes": [
                {"node_id": "n_root", "kind": "decision", "title": "总体架构决策"},
                {"node_id": "n_ui", "kind": "module", "title": "UI 控制栏"},
                # Subsystem A (4 nodes)
                {
                    "node_id": "n_dec",
                    "kind": "module",
                    "title": "解码引擎",
                    "attachments": [{"type": "url", "title": "Media3", "uri": "https://example.com/m3"}],
                },
                {"node_id": "n_sync", "kind": "module", "title": "音画同步时钟"},
                {"node_id": "n_drm", "kind": "artifact", "title": "DRM 接口契约"},
                {"node_id": "n_ref1", "kind": "reference", "title": "FFmpeg 规范"},
                # Subsystem B (4 nodes)
                {"node_id": "n_cache", "kind": "module", "title": "分片缓存网关"},
                {"node_id": "n_lru", "kind": "module", "title": "LRU 磁盘配额"},
                {"node_id": "n_pre", "kind": "module", "title": "预加载调度器"},
                {"node_id": "n_cav", "kind": "evidence", "title": "iOS 后台保活约束", "source_ref": "apple://bg"},
            ],
            "link_edges": [
                {"src": "n_root", "dst": "n_ui", "relation": "depends_on"},
                {"src": "n_root", "dst": "n_dec", "relation": "depends_on"},
                {"src": "n_ui", "dst": "n_dec", "relation": "depends_on"},
                {"src": "n_dec", "dst": "n_sync", "relation": "depends_on"},
                {"src": "n_dec", "dst": "n_drm", "relation": "depends_on"},
                {"src": "n_sync", "dst": "n_ref1", "relation": "references"},
                {"src": "n_dec", "dst": "n_cache", "relation": "depends_on"},
                {"src": "n_cache", "dst": "n_lru", "relation": "depends_on"},
                {"src": "n_cache", "dst": "n_pre", "relation": "depends_on"},
                {"src": "n_cav", "dst": "n_pre", "relation": "qualifies"},
            ],
        },
    )
    assert res.ok, res.error

    # 1. Lint & ContextCompiler both automatically detect overcrowding and suggest compact clusters
    lint = run_epistemic_lint(ws, "human", cvs.id)
    assert lint["compact_recommended"] is True
    assert len(lint["compaction_suggestions"]) >= 1
    assert any(f["code"] == "CANVAS_NEEDS_COMPACT" for f in lint["findings"])

    compiled = ws.compiler.compile("human", cvs.id, token_budget=2400)
    assert "[COMPACT SUGGESTED]" in compiled.text
    assert "compact_subcanvas" in compiled.text

    # 2. Reject non-convex cluster that would introduce a cycle via external bridging node
    # (n_root -> n_ui -> n_dec: folding {n_root, n_dec} without n_ui creates cycle through n_ui)
    bad_compact = backend.execute_tool(
        "human",
        "compact_subcanvas",
        {
            "source_canvas_id": cvs.id,
            "node_ids": ["n_root", "n_dec"],
            "subcanvas_title": "Bad NonConvex",
        },
    )
    assert not bad_compact.ok
    assert "cycle" in json.dumps(bad_compact.error).lower()

    # 3. Compact Subsystem A cleanly via tool (verifies attachment copy + cross-edge rewiring)
    compact_res = backend.execute_tool(
        "human",
        "compact_subcanvas",
        {
            "source_canvas_id": cvs.id,
            "node_ids": ["n_dec", "n_sync", "n_drm", "n_ref1"],
            "subcanvas_title": "播放解码引擎子系统",
        },
    )
    assert compact_res.ok, compact_res.error
    sub_id = compact_res.data["sub_canvas_id"]
    cap_id = compact_res.data["capsule_id"]
    mount_id = compact_res.data["mount_node_id"]

    # Sub-canvas has all 4 copied nodes & 3 internal edges, packed to v1
    sub_nodes = ws.canvas.list_working_nodes("human", sub_id)
    assert len(sub_nodes) == 4
    copied_dec = next(n for n in sub_nodes if n.id == "n_dec")
    assert len(copied_dec.attachments) == 1
    assert copied_dec.attachments[0].title == "Media3"
    assert len(ws.canvas.list_working_edges("human", sub_id)) == 3
    cap = ws.store.get_capsule(cap_id)
    assert cap.source_canvas_id == sub_id

    # Parent archived extracted nodes, mounted Capsule, and rewired boundary edges
    parent_active = [
        n for n in ws.canvas.list_working_nodes("human", cvs.id) if n.status != "archived"
    ]
    assert len(parent_active) == 7  # n_root, n_ui, mount_id + 4 Subsystem B nodes
    assert any(n.id == mount_id and n.kind == "capsule" for n in parent_active)
    parent_active_edges = [
        e for e in ws.canvas.list_working_edges("human", cvs.id) if e.status == "active"
    ]
    edge_pairs = {
        (e.src_ref.split(":")[1], e.dst_ref.split(":")[1], e.relation)
        for e in parent_active_edges
    }
    assert ("n_root", mount_id, "depends_on") in edge_pairs
    assert ("n_ui", mount_id, "depends_on") in edge_pairs
    assert (mount_id, "n_cache", "depends_on") in edge_pairs

    # 4. Also verify HTTP endpoint POST /api/canvases/{id}/compact for Subsystem B
    client = TestClient(app)
    http_res = client.post(
        f"/api/canvases/{cvs.id}/compact",
        json={
            "node_ids": ["n_cache", "n_lru", "n_pre", "n_cav"],
            "subcanvas_title": "离线缓存网关子系统",
        },
    )
    assert http_res.status_code == 200, http_res.text
    mount_b_id = http_res.json()["mount_node_id"]

    # Root canvas now cleanly holds 4 top-level nodes
    final_active = [
        n for n in ws.canvas.list_working_nodes("human", cvs.id) if n.status != "archived"
    ]
    assert len(final_active) == 4
    final_edges = [
        e for e in ws.canvas.list_working_edges("human", cvs.id) if e.status == "active"
    ]
    final_pairs = {
        (e.src_ref.split(":")[1], e.dst_ref.split(":")[1], e.relation)
        for e in final_edges
    }
    assert (mount_id, mount_b_id, "depends_on") in final_pairs
    final_lint = run_epistemic_lint(ws, "human", cvs.id)
    assert final_lint["compact_recommended"] is False


def test_delete_canvas_tool_and_rest_api_with_capsule_dependency_guard(tmp_path: Path) -> None:
    from memcanvas.backends import MemCanvasBackend
    from memcanvas.runtime import ComposableBackend

    app = create_app(tmp_path)
    ws = app.state.memcanvas.workspace
    root = ws.canvas.create_canvas("human", "Root Arch", canvas_id="del_root")
    ws.scope.grant("human", root.id, "admin")
    sub_used = ws.canvas.create_canvas("human", "Used Sub", canvas_id="del_used")
    ws.scope.grant("human", sub_used.id, "admin")
    sub_empty = ws.canvas.create_canvas("human", "Empty Sub", canvas_id="del_empty")
    ws.scope.grant("human", sub_empty.id, "admin")
    sub_extra = ws.canvas.create_canvas("human", "Extra Sub", canvas_id="del_extra")
    ws.scope.grant("human", sub_extra.id, "admin")

    backend = ComposableBackend(
        MemCanvasBackend(ws),
        extra_tools=build_epistemic_canvas_tools(ws),
    )

    # Pack sub_used and import it onto root -> must refuse deletion while mounted
    backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": sub_used.id,
            "upsert_nodes": [{"node_id": "u1", "kind": "module", "title": "Core Engine"}],
        },
    )
    pack_res = backend.execute_tool(
        "human",
        "pack_canvas",
        {"canvas_id": sub_used.id, "contract": {"purpose": "Core"}},
    )
    assert pack_res.ok, pack_res.error
    imp_res = backend.execute_tool(
        "human",
        "import_capsule",
        {"target_canvas_id": root.id, "capsule_id": pack_res.data["capsule_id"]},
    )
    assert imp_res.ok, imp_res.error

    refuse_res = backend.execute_tool("human", "delete_canvas", {"canvas_id": sub_used.id})
    assert not refuse_res.ok
    assert "imported by" in json.dumps(refuse_res.error).lower()

    # Delete unused sub-canvas via Agent tool
    del_tool = backend.execute_tool("human", "delete_canvas", {"canvas_id": sub_empty.id})
    assert del_tool.ok, del_tool.error
    assert all(c.id != sub_empty.id for c in ws.store.list_canvases())

    # Delete extra sub-canvas via REST DELETE /api/canvases/{canvas_id}
    client = TestClient(app)
    del_http = client.delete(f"/api/canvases/{sub_extra.id}")
    assert del_http.status_code == 200, del_http.text
    assert del_http.json()["deleted"] is True
    assert all(c.id != sub_extra.id for c in ws.store.list_canvases())

    # Unmount Capsule from root, then sub_used can be deleted cleanly, leaving only root
    mount_id = imp_res.data["node_id"]
    backend.execute_tool(
        "human",
        "mutate_graph",
        {"canvas_id": root.id, "archive_node_ids": [mount_id]},
    )
    del_used = backend.execute_tool("human", "delete_canvas", {"canvas_id": sub_used.id})
    assert del_used.ok, del_used.error

    # Last remaining canvas cannot be deleted
    del_last = backend.execute_tool("human", "delete_canvas", {"canvas_id": root.id})
    assert not del_last.ok
    assert "only remaining canvas" in json.dumps(del_last.error).lower()


def test_workspace_info_hierarchy_edges_stats_and_starter_canvas_on_switch(tmp_path: Path) -> None:
    from memcanvas.domain.models import CapsuleContract

    ws_root = tmp_path / "projects"
    ws_a = ws_root / "alpha_app"
    app = create_app(ws_a)
    state = app.state.memcanvas
    ws = state.workspace

    root = ws.canvas.create_canvas("human", "Alpha Root", canvas_id="a_root")
    ws.scope.grant("human", root.id, "admin")
    sub = ws.canvas.create_canvas("human", "Alpha Sub", canvas_id="a_sub")
    ws.scope.grant("human", sub.id, "admin")
    ws.canvas.mutate_graph_batch(
        "human",
        sub.id,
        expected_rev=0,
        nodes=[{"node_id": "s1", "kind": "module", "title": "Sub Mod"}],
        links=[],
    )
    cap, _ = ws.composition.pack_canvas(
        "human",
        sub.id,
        contract=CapsuleContract(purpose="Sub contract"),
        expected_rev=1,
    )
    mount_node, _ = ws.composition.import_capsule("human", root.id, cap.id, expected_rev=0)

    client = TestClient(app)
    info = client.get("/api/workspace").json()
    assert info["name"] == "alpha_app"
    assert info["workspaces_root"] == str(ws_root.resolve())
    assert len(info["hierarchy_edges"]) == 1
    assert info["hierarchy_edges"][0]["container_canvas_id"] == root.id
    assert info["hierarchy_edges"][0]["source_canvas_id"] == sub.id
    assert info["canvas_stats"][sub.id]["active_node_count"] == 1
    assert info["canvas_stats"][root.id]["capsule_node_count"] == 1

    tree = client.get("/api/workspace/tree").json()
    assert tree["workspace"]["name"] == "alpha_app"
    assert len(tree["canvases"]) == 2
    sub_entry = next(c for c in tree["canvases"] if c["id"] == sub.id)
    assert sub_entry["nodes"][0]["id"] == "s1"

    # Archiving the mounted Capsule node removes the hierarchy edge cleanly
    ws.canvas.mutate_graph_batch(
        "human",
        root.id,
        expected_rev=1,
        nodes=[
            {
                "node_id": mount_node.id,
                "kind": "capsule",
                "title": mount_node.title,
                "status": "archived",
            }
        ],
        links=[],
    )
    info_after_archive = client.get("/api/workspace").json()
    assert info_after_archive["hierarchy_edges"] == []

    # Switching to a brand-new project directory creates starter canvas + lists both workspaces
    ws_b = ws_root / "beta_app"
    switched = client.post("/api/workspace/open", json={"workspace_dir": str(ws_b)}).json()
    assert switched["name"] == "beta_app"
    assert switched["canvas_count"] == 1
    known_names = {item["name"] for item in switched["known_workspaces"]}
    assert {"alpha_app", "beta_app"}.issubset(known_names)


def test_semantic_edge_role_validation_and_question_allowed() -> None:
    from memcanvas.domain.errors import InvalidReferenceError

    ws = MemCanvasWorkspace(":memory:")
    cvs = ws.canvas.create_canvas("human", "Semantic Edge Guard", canvas_id="c_sem")
    rev = cvs.working_rev
    _, _, rev = ws.canvas.mutate_graph_batch(
        "human",
        cvs.id,
        expected_rev=rev,
        nodes=[
            {
                "node_id": "m_api",
                "kind": "module",
                "title": "BFF API",
                "content": "Routes & auth",
            },
            {
                "node_id": "ref_media3",
                "kind": "reference",
                "title": "Media3",
                "content": "OSS player",
            },
            {
                "node_id": "ev_bench",
                "kind": "evidence",
                "title": "Latency Trace",
                "content": "p95=80ms",
            },
            {
                "node_id": "q_cache",
                "kind": "question",
                "title": "Verify cache sizing",
                "content": "Needs data",
            },
        ],
        links=[],
    )

    with pytest.raises(InvalidReferenceError):
        ws.canvas.mutate_graph_batch(
            "human",
            cvs.id,
            expected_rev=rev,
            nodes=[],
            links=[
                {
                    "src_ref": "c_sem@HEAD:m_api",
                    "dst_ref": "c_sem@HEAD:ev_bench",
                    "relation": "depends_on",
                }
            ],
        )

    with pytest.raises(InvalidReferenceError):
        ws.canvas.mutate_graph_batch(
            "human",
            cvs.id,
            expected_rev=rev,
            nodes=[],
            links=[
                {
                    "src_ref": "c_sem@HEAD:m_api",
                    "dst_ref": "c_sem@HEAD:ref_media3",
                    "relation": "implements",
                }
            ],
        )

    # Proper engineering & scientific links succeed
    _, _, rev = ws.canvas.mutate_graph_batch(
        "human",
        cvs.id,
        expected_rev=rev,
        nodes=[],
        links=[
            {
                "src_ref": "c_sem@HEAD:m_api",
                "dst_ref": "c_sem@HEAD:ref_media3",
                "relation": "references",
            },
            {
                "src_ref": "c_sem@HEAD:ev_bench",
                "dst_ref": "c_sem@HEAD:m_api",
                "relation": "supports",
            },
            {
                "src_ref": "c_sem@HEAD:q_cache",
                "dst_ref": "c_sem@HEAD:ev_bench",
                "relation": "depends_on",
            },
        ],
    )
    assert rev >= 2


def test_pack_canvas_rejects_broken_working_edges() -> None:
    from memcanvas.domain.errors import ContractValidationError
    from memcanvas.domain.models import CapsuleContract, Edge

    ws = MemCanvasWorkspace(":memory:")
    cvs = ws.canvas.create_canvas("human", "Pack Health Gate", canvas_id="c_pack")
    rev = cvs.working_rev
    _, _, rev = ws.canvas.mutate_graph_batch(
        "human",
        cvs.id,
        expected_rev=rev,
        nodes=[
            {"node_id": "m_a", "kind": "module", "title": "Module A", "content": "A"},
            {"node_id": "m_b", "kind": "module", "title": "Module B", "content": "B"},
        ],
        links=[],
    )
    contract = CapsuleContract(purpose="Health check test", exported_node_ids=["m_a", "m_b"])

    # Simulate legacy self-loop stored directly in working edges
    _, rev = ws.store.upsert_working_edge(
        Edge(
            id="e_self",
            canvas_id=cvs.id,
            src_ref="c_pack@HEAD:m_a",
            dst_ref="c_pack@HEAD:m_a",
            relation="depends_on",
        ),
        expected_rev=rev,
    )
    with pytest.raises(ContractValidationError, match="self-loop"):
        ws.composition.pack_canvas("human", cvs.id, contract, expected_rev=rev)

    # Archive self-loop and inject a legacy dependency cycle
    _, rev = ws.store.upsert_working_edge(
        Edge(
            id="e_self",
            canvas_id=cvs.id,
            src_ref="c_pack@HEAD:m_a",
            dst_ref="c_pack@HEAD:m_a",
            relation="depends_on",
            status="archived",
        ),
        expected_rev=rev,
    )
    _, rev = ws.store.upsert_working_edge(
        Edge(
            id="e_ab",
            canvas_id=cvs.id,
            src_ref="c_pack@HEAD:m_a",
            dst_ref="c_pack@HEAD:m_b",
            relation="depends_on",
        ),
        expected_rev=rev,
    )
    _, rev = ws.store.upsert_working_edge(
        Edge(
            id="e_ba",
            canvas_id=cvs.id,
            src_ref="c_pack@HEAD:m_b",
            dst_ref="c_pack@HEAD:m_a",
            relation="depends_on",
        ),
        expected_rev=rev,
    )
    with pytest.raises(ContractValidationError, match="dependency cycle"):
        ws.composition.pack_canvas("human", cvs.id, contract, expected_rev=rev)

    # Archive one edge to break the cycle; pack_canvas now succeeds
    _, rev = ws.store.upsert_working_edge(
        Edge(
            id="e_ba",
            canvas_id=cvs.id,
            src_ref="c_pack@HEAD:m_b",
            dst_ref="c_pack@HEAD:m_a",
            relation="depends_on",
            status="archived",
        ),
        expected_rev=rev,
    )
    cap, _ = ws.composition.pack_canvas("human", cvs.id, contract, expected_rev=rev)
    assert cap.source_canvas_id == cvs.id


def test_lint_canvas_reports_structural_and_semantic_findings() -> None:
    from memcanvas.domain.models import Edge

    ws = MemCanvasWorkspace(":memory:")
    cvs = ws.canvas.create_canvas("human", "Architecture Lint", canvas_id="c_lint")
    rev = cvs.working_rev
    _, _, rev = ws.canvas.mutate_graph_batch(
        "human",
        cvs.id,
        expected_rev=rev,
        nodes=[
            {
                "node_id": "n_old123",
                "kind": "module",
                "title": "Archived Old Node",
                "status": "archived",
            },
            {
                "node_id": "m_backend",
                "kind": "module",
                "title": "Overloaded Backend",
                "content": "\n".join(
                    [
                        "- BFF / API auth & routing",
                        "- Metadata & playback authorization",
                        "- Accounts & social graph",
                        "- Creator moderation pipeline",
                        "- Recommendation & search ranker",
                        "- Billing & membership entitlements",
                    ]
                ),
            },
            {
                "node_id": "m_client",
                "kind": "module",
                "title": "Client App",
                "content": "Uses [n_old123] and legacy missing ref [n_gone456].",
            },
            {"node_id": "ref_spec", "kind": "reference", "title": "Design Spec", "content": "RFC"},
            {
                "node_id": "art_risks",
                "kind": "artifact",
                "title": "Milestones & Risks",
                "content": "M0-M4",
            },
        ],
        links=[
            {
                "src_ref": "c_lint@HEAD:m_client",
                "dst_ref": "c_lint@HEAD:m_backend",
                "relation": "depends_on",
            },
        ],
    )
    # Inject a legacy wrong semantic edge directly into store
    _, rev = ws.store.upsert_working_edge(
        Edge(
            id="e_bad_sem",
            canvas_id=cvs.id,
            src_ref="c_lint@HEAD:m_backend",
            dst_ref="c_lint@HEAD:ref_spec",
            relation="implements",
        ),
        expected_rev=rev,
    )

    lint = run_epistemic_lint(ws, "human", cvs.id)
    codes = {f["code"] for f in lint["findings"]}
    assert "SEMANTIC_RELATION_MISMATCH" in codes
    assert "ISOLATED_NODE" in codes
    assert "STALE_NODE_CITATION" in codes
    assert "OVERLOADED_MODULE" in codes
    isolated_nodes = {f["node_id"] for f in lint["findings"] if f["code"] == "ISOLATED_NODE"}
    assert isolated_nodes == {"art_risks"}
    stale_targets = {
        f.get("cited_node_id")
        for f in lint["findings"]
        if f["code"] == "STALE_NODE_CITATION"
    }
    assert {"n_old123", "n_gone456"}.issubset(stale_targets)
    assert lint["ready_to_pack"] is False
