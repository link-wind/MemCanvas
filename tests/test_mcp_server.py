"""Protocol and end-to-end stdio tests for the lean 6-tool packages/memcanvas-mcp plugin."""

from __future__ import annotations

import io
import json
from pathlib import Path

from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp import MemCanvasMCPServer
from memcanvas_server.demo import seed_scientific_demo


def test_mcp_server_lean_six_tools_and_resources(tmp_path: Path) -> None:
    ws = MemCanvasWorkspace(tmp_path / "mcp_test.db")
    seed_scientific_demo(ws)
    server = MemCanvasMCPServer(ws)

    # 1. Initialize handshake
    init = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["serverInfo"]["name"] == "memcanvas-mcp"

    # Notification returns None
    assert server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # 2. Canvas primitives, workspace memory, and drift sync.
    tools_resp = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp is not None
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert tool_names == {
        "memcanvas_overview",
        "memcanvas_compile",
        "memcanvas_mutate",
        "memcanvas_pack",
        "memcanvas_expand",
        "memcanvas_trace_impact",
        "memcanvas_memory",
        "memcanvas_sync_drift",
        "memcanvas_init_repo",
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
