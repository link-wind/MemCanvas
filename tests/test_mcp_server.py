"""Protocol and end-to-end stdio tests for the MemCanvas MCP plugin."""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.engine.lint import run_epistemic_lint
from memcanvas.engine.repo_sync import _infer_blueprint_zone
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp import MemCanvasMCPServer
from memcanvas_server.demo import seed_scientific_demo


def test_mcp_server_full_tools_and_resources(tmp_path: Path) -> None:
    ws = MemCanvasWorkspace(tmp_path / "mcp_test.db")
    seed_scientific_demo(ws)
    server = MemCanvasMCPServer(ws)

    # 1. Initialize handshake
    init = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["serverInfo"]["name"] == "memcanvas-mcp"
    assert init["result"]["serverInfo"]["version"] == "0.3.0"

    # Notification returns None
    assert server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # 2. Canvas primitives, workspace memory, and drift sync.
    tools_resp = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp is not None
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert tool_names == {
        "memcanvas_overview",
        "memcanvas_thread_read",
        "memcanvas_compile",
        "memcanvas_mutate",
        "memcanvas_pack",
        "memcanvas_expand",
        "memcanvas_trace_impact",
        "memcanvas_memory",
        "memcanvas_sync_drift",
        "memcanvas_init_repo",
        "memcanvas_propose",
    }

    # 3. Overview (canvas topology + live epistemic lint)
    ov_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "memcanvas_overview", "arguments": {"canvas_id": "lit_indexing"}},
        }
    )
    assert ov_resp is not None
    ov_data = json.loads(ov_resp["result"]["content"][0]["text"])
    assert ov_data["canvas"]["id"] == "lit_indexing"
    assert "lint" in ov_data

    # 4. Atomic mutate (create canvas + batch nodes + $temp_id edges in one MCP call)
    mut_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_mutate",
                "arguments": {
                    "create_canvas_title": "Codex Plugin Notes",
                    "canvas_id": "c_plugin",
                    "upsert_nodes": [
                        {
                            "temp_id": "$e1",
                            "kind": "evidence",
                            "title": "Bench result",
                            "source_ref": "file://bench.py#L10",
                        },
                        {"temp_id": "$c1", "kind": "claim", "title": "Use SQLite WAL"},
                    ],
                    "link_edges": [{"src": "$e1", "dst": "$c1", "relation": "supports"}],
                },
            },
        }
    )
    assert mut_resp is not None
    assert mut_resp["result"]["isError"] is False
    mut_data = json.loads(mut_resp["result"]["content"][0]["text"])
    assert mut_data["canvas_id"] == "c_plugin"
    assert len(mut_data["node_ids"]) == 2
    assert len(mut_data["edge_ids"]) == 1

    # 5. Compile + trace_impact + pack (Linter rescue)
    comp_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_compile",
                "arguments": {
                    "canvas_id": "comp_retrieval_proposal",
                    "query": "VRAM 24GB Kestrel",
                    "token_budget": 350,
                },
            },
        }
    )
    assert comp_resp is not None
    comp_data = json.loads(comp_resp["result"]["content"][0]["text"])
    assert len(comp_data["expansion_hints"]) >= 2

    impact_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_trace_impact",
                "arguments": {"canvas_id": "lit_indexing"},
            },
        }
    )
    assert impact_resp is not None
    impact_data = json.loads(impact_resp["result"]["content"][0]["text"])
    assert "comp_retrieval_proposal" in impact_data["affected_canvas_ids"]

    pack_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_pack",
                "arguments": {
                    "canvas_id": "lit_indexing",
                    "purpose": "MCP pack without caveats",
                    "exported_node_ids": ["n_helios"],
                },
            },
        }
    )
    assert pack_resp is not None
    pack_data = json.loads(pack_resp["result"]["content"][0]["text"])
    assert len(pack_data["capsule"]["lint_warnings"]) >= 1
    assert len(pack_data["capsule"]["system_caveat_refs"]) >= 1

    # 6. Resources & stdio transport
    res_list = server.handle_message({"jsonrpc": "2.0", "id": 8, "method": "resources/list"})
    assert res_list is not None
    uris = {r["uri"] for r in res_list["result"]["resources"]}
    assert "memcanvas://workspace/summary" in uris
    assert "memcanvas://canvas/comp_retrieval_proposal/context" in uris

    stdin = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}) + "\n")
    stdout = io.StringIO()
    server.run_stdio(stdin=stdin, stdout=stdout)
    assert json.loads(stdout.getvalue().strip()) == {"jsonrpc": "2.0", "id": 99, "result": {}}
    ws.close()


def test_mcp_slim_profile_and_compact_payloads(tmp_path: Path) -> None:
    ws = MemCanvasWorkspace(tmp_path / "mcp_slim.db")
    seed_scientific_demo(ws)
    slim_server = MemCanvasMCPServer(ws, profile="slim")

    tools_resp = slim_server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert tools_resp is not None
    slim_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert slim_names == {
        "memcanvas_overview",
        "memcanvas_thread_read",
        "memcanvas_compile",
        "memcanvas_mutate",
        "memcanvas_expand",
        "memcanvas_sync_drift",
    }

    # Compact default compile trims UI-only report details and emits single-line JSON.
    compact_resp = slim_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_compile",
                "arguments": {
                    "canvas_id": "comp_retrieval_proposal",
                    "query": "VRAM 24GB Kestrel",
                    "token_budget": 350,
                },
            },
        }
    )
    assert compact_resp is not None
    raw_text = compact_resp["result"]["content"][0]["text"]
    assert "\n  " not in raw_text
    compact_data = json.loads(raw_text)
    assert "routed_canvases" in compact_data["report"]
    assert "node_decisions" not in compact_data["report"]
    assert "buckets" not in compact_data["report"]

    # Explicit include_report=True restores detailed audit report.
    full_resp = slim_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "memcanvas_compile",
                "arguments": {
                    "canvas_id": "comp_retrieval_proposal",
                    "query": "VRAM 24GB Kestrel",
                    "token_budget": 350,
                    "include_report": True,
                },
            },
        }
    )
    assert full_resp is not None
    full_data = json.loads(full_resp["result"]["content"][0]["text"])
    assert "node_decisions" in full_data["report"]
    assert "buckets" in full_data["report"]
    ws.close()


def test_resolve_default_workspace_isolates_repos_and_prefers_bound(tmp_path: Path) -> None:
    from memcanvas.engine.repo_sync import write_workspace_meta
    from memcanvas_mcp.cli import resolve_default_workspace

    workspaces_root = tmp_path / "workspaces"
    workspaces_root.mkdir()

    # Priority 4: plain non-git directory falls back to default_workspace.
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()
    assert (
        resolve_default_workspace(scratch_dir, workspaces_root=workspaces_root)
        == (workspaces_root / "default_workspace").resolve()
    )

    # Priority 3: unbound Git repo resolves to deterministic isolated workspace, not default.
    repo_a = tmp_path / "org_a" / "alpha-app"
    (repo_a / ".git").mkdir(parents=True)
    nested_a = repo_a / "src" / "core"
    nested_a.mkdir(parents=True)
    isolated_a = resolve_default_workspace(nested_a, workspaces_root=workspaces_root)
    assert isolated_a == (workspaces_root / "alpha-app").resolve()

    # Persist binding for repo_a; a second repo with the same name gets a hash suffix.
    isolated_a.mkdir(parents=True)
    write_workspace_meta(isolated_a, {"name": "alpha-app", "repo": {"root": str(repo_a.resolve())}})
    repo_b = tmp_path / "org_b" / "alpha-app"
    (repo_b / ".git").mkdir(parents=True)
    isolated_b = resolve_default_workspace(repo_b, workspaces_root=workspaces_root)
    assert isolated_b != isolated_a
    assert isolated_b.name.startswith("alpha-app-")
    assert len(isolated_b.name) == len("alpha-app-") + 6

    # Priority 2: existing custom-named bound workspace encloses cwd (even from nested dir).
    repo_c = tmp_path / "gemineko-app"
    (repo_c / ".git").mkdir(parents=True)
    nested_c = repo_c / "lib" / "protocols"
    nested_c.mkdir(parents=True)
    bound_c = workspaces_root / "custom-gemineko"
    bound_c.mkdir()
    write_workspace_meta(
        bound_c,
        {"name": "custom-gemineko", "repo": {"root": str(repo_c.resolve())}},
    )
    assert (
        resolve_default_workspace(nested_c, workspaces_root=workspaces_root)
        == bound_c.resolve()
    )

    # Priority 1: co-located `<repo>/.memcanvas/` takes precedence over `~/.memcanvas/*`.
    colocated_c = repo_c / ".memcanvas"
    colocated_c.mkdir()
    (colocated_c / "workspace.json").write_text("{}", encoding="utf-8")
    assert (
        resolve_default_workspace(nested_c, workspaces_root=workspaces_root)
        == colocated_c.resolve()
    )


@pytest.fixture
def mcp() -> Iterator[MemCanvasMCPServer]:
    with MemCanvasWorkspace(":memory:") as ws:
        yield MemCanvasMCPServer(ws)


def test_full_tools_list_budget_and_contracts(mcp: MemCanvasMCPServer) -> None:
    stdout = io.StringIO()
    mcp.run_stdio(io.StringIO('{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'), stdout)
    assert len(stdout.getvalue()) <= 7500
    tools = json.loads(stdout.getvalue())["result"]["tools"]
    schemas = {tool["name"]: tool["inputSchema"]["properties"] for tool in tools}
    mutate = schemas["memcanvas_mutate"]
    item = mutate["upsert_nodes"]["items"]
    assert "required" not in item
    assert item["anyOf"] == [{"required": ["node_id"]}, {"required": ["kind", "title"]}]
    node = item["properties"]
    assert node["zone"] == mutate["import_zone"]
    assert node["zone"]["enum"] == ["entry", "core", "external", "crosscutting"]
    assert node["extension_point"] == mutate["import_extension_point"]
    assert node["extension_point"]["type"] == ["boolean", "string"]
    assert node["metadata"]["type"] == "object"
    attachment = node["attachments"]["items"]
    assert attachment["required"] == ["type", "title", "uri"]
    fields = attachment["properties"]
    assert fields["type"]["enum"] == ["code_ref", "html", "image", "repo", "url", "doc"]
    assert fields["line_start"] == fields["line_end"] == {"type": "integer"}
    for field, description in {
        "key_claims": "{statement, evidence_node_ids}",
        "caveats_and_assumptions": "{condition, source_node_ids}",
        "assumptions": "{statement, scope, source_node_ids}",
        "constraints": "{key, value, scope, severity, source_node_ids}",
        "dependencies": "{capsule_id, version, reason}",
    }.items():
        schema = schemas["memcanvas_pack"][field]
        assert schema["type"] == "array" and schema["items"]["type"] == "object"
        assert schema["description"] == description


def test_blueprint_partial_updates_and_lean_overview(mcp: MemCanvasMCPServer) -> None:
    created = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "app",
            "create_canvas_title": "App",
            "upsert_nodes": [
                {
                    "node_id": "api",
                    "kind": "module",
                    "title": "Checkout",
                    "zone": "entry",
                    "extension_point": "Payment provider",
                    "metadata": {"owner": "billing"},
                    "attachments": [{"type": "html", "title": "Demo", "uri": "demo.html"}],
                },
                {"node_id": "note", "kind": "decision", "title": "Use local storage"},
            ],
        },
    )
    updated = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "app",
            "expected_rev": created["working_rev"],
            "upsert_nodes": [{"node_id": "api", "progress": "verified"}],
        },
    )
    assert updated["updated_node_ids"] == ["api"]
    overview = mcp.call_tool("memcanvas_overview", {"canvas_id": "app"})
    nodes = {n["id"]: n for n in overview["nodes"]}
    api = nodes["api"]
    assert api["title"] == "Checkout" and api["kind"] == "module"
    assert api["progress"] == "verified" and api["attachments"][0]["uri"] == "demo.html"
    assert api["zone"] == "entry" and api["extension_point"] == "Payment provider"
    assert "metadata" not in api
    assert "zone" not in nodes["note"] and "extension_point" not in nodes["note"]
    mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "app",
            "upsert_nodes": [{"node_id": "api", "zone": "core", "extension_point": False}],
        },
    )
    saved = mcp.workspace.store.get_working_node("app", "api")
    assert saved.metadata == {"owner": "billing", "zone": "core"}
    overview = mcp.call_tool("memcanvas_overview", {"canvas_id": "app"})
    assert all("extension_point" not in node for node in overview["nodes"])


def _create_module(mcp: MemCanvasMCPServer, canvas_id: str) -> None:
    mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": canvas_id,
            "create_canvas_title": canvas_id,
            "upsert_nodes": [{"node_id": "mod", "kind": "module", "title": canvas_id}],
        },
    )


def test_import_placement_revision_and_atomic_rollback(mcp: MemCanvasMCPServer) -> None:
    _create_module(mcp, "db")
    cap = mcp.call_tool("memcanvas_pack", {"canvas_id": "db", "purpose": "Ledger"})["capsule"]
    _create_module(mcp, "app")
    store = mcp.workspace.store
    before = store.get_canvas("app").working_rev
    args = {
        "canvas_id": "app",
        "expected_rev": before,
        "import_capsule_id": cap["id"],
        "import_node_id": "ledger",
        "import_zone": "external",
        "import_extension_point": True,
    }
    # A later failure must undo the import, placement, import record and revision bumps.
    with pytest.raises(InvalidReferenceError, match="kind and title"):
        mcp.call_tool("memcanvas_mutate", {**args, "upsert_nodes": [{"node_id": "missing"}]})
    assert store.get_canvas("app").working_rev == before
    assert store.list_canvas_imports("app") == []
    assert [n.id for n in store.list_working_nodes("app")] == ["mod"]

    result = mcp.call_tool("memcanvas_mutate", args)
    assert result["working_rev"] == result["imported_capsule"]["working_rev"]
    assert result["working_rev"] == store.get_canvas("app").working_rev > before
    node = store.get_working_node("app", "ledger")
    assert node.kind == "capsule" and node.source_ref == "db@v1"
    assert node.title == "[Capsule] db @v1" and "Purpose: Ledger" in node.content
    assert node.metadata == {
        "capsule_id": cap["id"],
        "source_canvas_id": "db",
        "source_version": 1,
        "zone": "external",
        "extension_point": True,
    }
    overview = mcp.call_tool("memcanvas_overview", {"canvas_id": "app"})
    imported = next(n for n in overview["nodes"] if n["id"] == "ledger")
    assert imported["zone"] == "external" and imported["extension_point"] is True


def test_pack_typed_contract_and_overview_composition_tiers(mcp: MemCanvasMCPServer) -> None:
    _create_module(mcp, "db")
    v1 = mcp.call_tool("memcanvas_pack", {"canvas_id": "db", "purpose": "DB v1"})["capsule"]
    v2 = mcp.call_tool("memcanvas_pack", {"canvas_id": "db", "purpose": "DB v2"})["capsule"]
    _create_module(mcp, "billing")
    pack = {
        "canvas_id": "billing",
        "purpose": "Charge customers",
        "assumptions": [
            {
                "statement": "Requires locks",
                "key": "locks",
                "required": True,
                "scope": "storage",
                "source_node_ids": ["mod"],
            }
        ],
        "constraints": [
            {
                "key": "writers",
                "value": "one",
                "scope": "storage",
                "severity": "hard",
                "source_node_ids": ["mod"],
            }
        ],
        "dependencies": [{"capsule_id": v1["id"], "version": 1, "reason": "Ledger"}],
        "open_questions": ["Can writes be batched?"],
    }
    with pytest.raises(InvalidReferenceError, match="version"):
        mcp.call_tool(
            "memcanvas_pack",
            {**pack, "dependencies": [{"capsule_id": v1["id"], "version": 2}]},
        )
    cap = mcp.call_tool("memcanvas_pack", pack)["capsule"]
    contract = cap["contract"]
    assert contract["assumptions"][0]["domain"] == "storage"
    assert contract["constraints"][0] == {
        "statement": "writers=one",
        "key": "writers",
        "value": "one",
        "domain": "storage",
        "severity": "hard",
        "source_node_ids": ["mod"],
    }
    assert contract["dependencies"] == [
        {
            "capsule_id": v1["id"],
            "source_canvas_id": "db",
            "source_version": 1,
            "reason": "Ledger",
        }
    ]
    assert contract["open_questions"] == pack["open_questions"]

    _create_module(mcp, "app")
    first = mcp.call_tool("memcanvas_mutate", {"canvas_id": "app", "import_capsule_id": v2["id"]})
    result = mcp.call_tool(
        "memcanvas_mutate",
        {
            "canvas_id": "app",
            "expected_rev": first["working_rev"],
            "import_capsule_id": cap["id"],
            "import_zone": "core",
            "upsert_nodes": [{"node_id": "mod", "progress": "building"}],
        },
    )
    overview = mcp.call_tool("memcanvas_overview", {"canvas_id": "app"})
    assert result["working_rev"] == overview["canvas"]["working_rev"]
    assert result["working_rev"] > result["imported_capsule"]["working_rev"]
    findings = {f["code"]: f for f in overview["lint"]["findings"]}
    assert findings["DIAMOND_VERSION_SKEW"]["tier"] == "L1"
    assert findings["UNSATISFIED_ASSUMPTION"]["tier"] == "L2"
    assert "tier" not in findings["NO_CAVEAT_OR_COUNTEREVIDENCE"]


def test_native_contract_and_extension_only_import(mcp: MemCanvasMCPServer) -> None:
    _create_module(mcp, "db")
    db = mcp.call_tool("memcanvas_pack", {"canvas_id": "db", "purpose": "Store"})["capsule"]
    _create_module(mcp, "api")
    dependency = {
        "capsule_id": db["id"],
        "source_canvas_id": "db",
        "source_version": db["source_version"],
        "reason": "Persistence",
    }
    api = mcp.call_tool(
        "memcanvas_pack",
        {
            "canvas_id": "api",
            "purpose": "Expose storage",
            "dependencies": [dependency],
            "constraints": [
                {
                    "statement": "Serialize writes",
                    "domain": "storage",
                    "key": "writers",
                    "value": "one",
                }
            ],
        },
    )["capsule"]
    assert api["contract"]["dependencies"] == [dependency]
    assert api["contract"]["constraints"][0]["statement"] == "Serialize writes"
    mcp.call_tool(
        "memcanvas_mutate",
        {
            "create_canvas_title": "App",
            "canvas_id": "app",
            "import_capsule_id": api["id"],
            "import_extension_point": "Routes",
        },
    )
    (node,) = mcp.call_tool("memcanvas_overview", {"canvas_id": "app"})["nodes"]
    assert node["extension_point"] == "Routes" and "zone" not in node


@pytest.mark.parametrize(
    ("path", "zone"),
    [
        ("packages/memcanvas-server", "entry"),
        ("packages/memcanvas-mcp", "entry"),
        ("packages/memcanvas-core", "core"),
        ("apps/desktop", "entry"),
        ("lib/app", "entry"),
        ("lib/features", "entry"),
        ("lib/core", "core"),
        ("lib/data", "external"),
        ("lib/protocols", "external"),
        ("lib/shared", "crosscutting"),
        ("android", "crosscutting"),
        ("macos", "crosscutting"),
        ("test", "crosscutting"),
        ("src/capital", "core"),
        ("src/metadata", "core"),
        ("src/API", "entry"),
        ("packages/my_db", "external"),
        ("src/engine", "core"),
    ],
)
def test_blueprint_zone_precedence(path: str, zone: str) -> None:
    assert _infer_blueprint_zone(path) == zone


@pytest.mark.parametrize("mode", ["new", "existing"])
def test_init_repo_blueprint_and_mcp_onboarding(tmp_path: Path, mode: str) -> None:
    repo = tmp_path / "server"
    repo.mkdir()
    expected = {"server": "core"}
    if mode == "existing":
        modules = {
            "apps/desktop": "entry",
            "packages/memcanvas-mcp": "entry",
            "packages/memcanvas-core": "core",
            "lib/data": "external",
            "lib/shared": "crosscutting",
        }
        for path in modules:
            (repo / path).mkdir(parents=True)
            (repo / path / "main.py").write_text("def run(): pass\n", encoding="utf-8")
        expected.update(modules)
    mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path / "workspace")
    try:
        result = mcp.call_tool("memcanvas_init_repo", {"repo_root": str(repo)})
        assert result["effective_mode"] == mode
        nodes = mcp.workspace.store.list_working_nodes(result["canvas_id"])
        assert {n.title: n.metadata["zone"] for n in nodes if n.kind == "module"} == expected
        prompt = result["suggested_onboarding_prompt"]
        for tool in ("overview", "mutate", "pack", "memory", "propose"):
            assert f"memcanvas_{tool}" in prompt
        for term in ("zone", "entry", "core", "external", "crosscutting", "extension_point"):
            assert term in prompt
        assert "get_canvas_overview" not in prompt and "list_repo_files" not in prompt
    finally:
        mcp.workspace.close()


def test_init_repo_reduces_transitive_module_imports(tmp_path: Path) -> None:
    repo = tmp_path / "billing"
    for path, content in {
        "src/api/routes.py": "from src.db.store import save\nfrom src.service.orders import buy\n",
        "src/service/orders.py": "from src.db.store import save\ndef buy(): save()\n",
        "src/db/store.py": "def save(): pass\n",
        "src/cli/main.py": "def main(): pass\n",
    }.items():
        target = repo / path
        target.parent.mkdir(parents=True)
        target.write_text(content, encoding="utf-8")

    mcp = MemCanvasMCPServer.from_workspace_dir(tmp_path / "workspace")
    try:
        result = mcp.call_tool("memcanvas_init_repo", {"repo_root": str(repo)})
        cid = result["canvas_id"]
        store = mcp.workspace.store
        titles = {f"{cid}@HEAD:{n.id}": n.title for n in store.list_working_nodes(cid)}
        dependencies = {
            (titles[e.src_ref], titles[e.dst_ref])
            for e in store.list_working_edges(cid)
            if e.relation == "depends_on"
        }
        assert dependencies == {
            ("billing", "src/api"),
            ("billing", "src/cli"),
            ("src/api", "src/service"),
            ("src/service", "src/db"),
        }
    finally:
        mcp.workspace.close()


@pytest.mark.parametrize(
    ("size", "shortcut_count", "expect_hint"),
    [
        (6, 0, False),
        (6, 1, False),
        (6, 4, False),
        (6, 5, True),
        (6, 10, True),
        (11, 1, True),
        (12, 0, False),
    ],
)
def test_lint_transitive_dependencies(
    mcp: MemCanvasMCPServer, size: int, shortcut_count: int, expect_hint: bool
) -> None:
    ws = mcp.workspace
    cid = ws.canvas.create_canvas("human", "Architecture").id
    chain = [(i, i + 1) for i in range(size - 1)]
    shortcuts = [(i, j) for i in range(size) for j in range(i + 2, size)][:shortcut_count]
    links = [
        {"src_ref": f"{cid}@HEAD:m{i}", "dst_ref": f"{cid}@HEAD:m{j}", "relation": "depends_on"}
        for i, j in chain + shortcuts
    ]
    # A caveat keeps the canvas packable and contributes to the active edge threshold.
    links.append(
        {"src_ref": f"{cid}@HEAD:m1", "dst_ref": f"{cid}@HEAD:m0", "relation": "qualifies"}
    )
    _, edges, _ = ws.canvas.mutate_graph_batch(
        "human",
        cid,
        expected_rev=0,
        nodes=[{"node_id": f"m{i}", "kind": "module", "title": f"M{i}"} for i in range(size)],
        links=links,
    )
    lint = run_epistemic_lint(ws, "human", cid)
    assert lint["ready_to_pack"] is True
    hints = [f for f in lint["findings"] if f["code"] == "REDUNDANT_TRANSITIVE_EDGE"]
    if not expect_hint:
        assert not hints
        return
    (hint,) = hints
    assert hint["severity"] == "info" and hint["node_id"] is None
    ids = {(e.src_ref, e.dst_ref): e.id for e in edges}
    assert hint["edge_ids"] == [
        ids[f"{cid}@HEAD:m{i}", f"{cid}@HEAD:m{j}"] for i, j in shortcuts[:8]
    ]
    assert hint["message"].count(" -> ") == min(shortcut_count, 4)
    for i, j in shortcuts[:4]:
        assert f"m{i} -> m{j}" in hint["message"]
