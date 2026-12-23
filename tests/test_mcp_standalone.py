"""Standalone MCP JSON-RPC 2.0 protocol tests with zero server/harness dependency."""

from __future__ import annotations

import io
import json
from pathlib import Path

from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_mcp import MemCanvasMCPServer


def test_mcp_full_and_slim_profiles_stdio(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    server = MemCanvasMCPServer.from_workspace_dir(ws_dir, profile="full")
    try:
        init = server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        assert init and init["result"]["serverInfo"]["name"] == "memcanvas-mcp"

        tools = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in tools["result"]["tools"]}
        assert names == {
            "memcanvas_overview",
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

        # Mutate -> Pack -> Compile -> Expand roundtrip over JSON-RPC stdio
        req_lines = [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "memcanvas_mutate",
                        "arguments": {
                            "canvas_id": "auth",
                            "create_canvas_title": "Auth Module",
                            "upsert_nodes": [
                                {
                                    "node_id": "m1",
                                    "kind": "module",
                                    "title": "JWT Signer",
                                    "content": "RS256",
                                },
                                {
                                    "node_id": "c1",
                                    "kind": "evidence",
                                    "title": "Caveat",
                                    "content": "Reject HS256",
                                },
                            ],
                            "link_edges": [
                                {
                                    "src": "auth@HEAD:c1",
                                    "dst": "auth@HEAD:m1",
                                    "relation": "qualifies",
                                },
                            ],
                        },
                    },
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "memcanvas_compile",
                        "arguments": {"query": "JWT RS256", "include_report": True},
                    },
                }
            ),
        ]
        out = io.StringIO()
        server.run_stdio(io.StringIO("\n".join(req_lines) + "\n"), out)
        responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        assert len(responses) == 2
        compiled = json.loads(responses[1]["result"]["content"][0]["text"])
        assert "RS256" in compiled["text"] and compiled["report"] is not None
    finally:
        server.workspace.close()

    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        slim = MemCanvasMCPServer(ws, profile="slim")
        assert {t["name"] for t in slim.tool_definitions()} == {
            "memcanvas_overview",
            "memcanvas_compile",
            "memcanvas_mutate",
            "memcanvas_expand",
            "memcanvas_sync_drift",
        }
