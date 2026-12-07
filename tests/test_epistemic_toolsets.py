"""Tests for ComposableBackend, epistemic canvas tools, and desktop provenance ingestion."""

from __future__ import annotations

from pathlib import Path

import pytest
from memcanvas.backends import MemCanvasBackend
from memcanvas.runtime import ComposableBackend, build_epistemic_canvas_tools
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.ingestion import html_to_markdown, ingest_webpage
from memcanvas_server.state import ServerState
from memcanvas_server.toolsets import build_desktop_acquisition_tools


def test_composable_backend_mutate_graph_temp_ids_and_epistemic_lint() -> None:
    ws = MemCanvasWorkspace(":memory:")
    base = MemCanvasBackend(ws)
    backend = ComposableBackend(base, extra_tools=build_epistemic_canvas_tools(ws))

    # Mutating tool metadata automatically covers both base and epistemic write tools.
    mut = backend.mutating_tool_names()
    assert "mutate_graph" in mut
    assert "create_canvas" in mut
    assert "lint_canvas" not in mut

    # 1. Create canvas via tool
    created = backend.execute_tool(
        "human", "create_canvas", {"title": "MCP Architecture Tradeoffs", "canvas_id": "c_mcp"}
    )
    assert created.ok
    assert created.data["canvas_id"] == "c_mcp"

    # 2. Atomically create nodes + resolve $temp_id edges in one call
    res = backend.execute_tool(
        "human",
        "mutate_graph",
        {
            "canvas_id": "c_mcp",
            "upsert_nodes": [
                {
                    "temp_id": "$ev1",
                    "kind": "evidence",
                    "title": "6-tool MCP minimizes prompt bloat",
                    "content": "Fewer orthogonal tools improve tool selection.",
                    "source_ref": "web_mcp#p1_c1",
                },
                {
                    "temp_id": "$ev2",
                    "kind": "evidence",
                    "title": "Local stdio limits remote sharing",
                    "content": "Requires Streamable HTTP for multi-user deployment.",
                    "source_ref": "web_mcp#p1_c2",
                },
                {
                    "temp_id": "$cl1",
                    "kind": "claim",
                    "title": "Keep MCP plugin strictly lean",
                    "content": "Expose 6 cognitive primitives only.",
                },
            ],
            "link_edges": [
                {"src": "$ev1", "dst": "$cl1", "relation": "supports", "rationale": "Token budget"},
                {
                    "src": "$ev2",
                    "dst": "$cl1",
                    "relation": "qualifies",
                    "rationale": "Single-user local stdio scope",
                },
            ],
        },
    )
    assert res.ok
    assert len(res.data["node_ids"]) == 3
    assert len(res.data["edge_ids"]) == 2
    assert res.data["epistemic_warning_count"] == 0

    # 3. Overview & lint & trace_impact all work cleanly
    ov = backend.execute_tool("human", "get_canvas_overview", {"canvas_id": "c_mcp"})
    assert ov.ok
    assert len(ov.data["nodes"]) == 3
    assert len(ov.data["edges"]) == 2

    lint = backend.execute_tool("human", "lint_canvas", {"canvas_id": "c_mcp"})
    assert lint.ok
    assert lint.data["ready_to_pack"] is True

    ev2_id = res.data["temp_id_map"]["$ev2"]
    cl1_id = res.data["temp_id_map"]["$cl1"]
    impact = backend.execute_tool(
        "human", "trace_impact", {"canvas_id": "c_mcp", "node_id": ev2_id}
    )
    assert impact.ok
    assert cl1_id in impact.data["affected_node_ids"]

    # 4. Read-only safety mode strips write tool specs AND blocks write calls at execution time
    ro_backend = ComposableBackend(
        base, extra_tools=build_epistemic_canvas_tools(ws), read_only=True
    )
    ro_names = {s.name for s in ro_backend.get_tool_specs("human")}
    assert "mutate_graph" not in ro_names
    assert "upsert_node" not in ro_names
    assert "lint_canvas" in ro_names
    blocked = ro_backend.execute_tool("human", "mutate_graph", {"canvas_id": "c_mcp"})
    assert not blocked.ok
    assert blocked.error is not None and blocked.error["code"] == "READ_ONLY_MODE"
    ws.close()


def test_webpage_html_extraction_ssrf_guard_and_corpus_tool(tmp_path: Path) -> None:
    sample_html = (
        "<html><head><title>Agent Memory Spec</title>"
        "<script>alert(1)</script><style>body{}</style></head>"
        "<body><nav>Home</nav><article><h1>Contractual Memory</h1>"
        "<p>Explicit caveats prevent silent summary drift in long-horizon agents.</p>"
        "</article></body></html>"
    )
    title, md = html_to_markdown(sample_html)
    assert title == "Agent Memory Spec"
    assert "Contractual Memory" in md
    assert "alert(1)" not in md

    state = ServerState(tmp_path / "ws_acq")
    try:
        doc, chunks = ingest_webpage(
            state.workspace.store,
            tmp_path / "ws_acq" / "corpus",
            "https://example.com/memory-spec",
            raw_html=sample_html,
        )
        assert doc.title == "Agent Memory Spec"
        assert len(chunks) >= 1

        # SSRF protection must block localhost / private IP URLs
        with pytest.raises(ValueError, match="Blocked local"):
            ingest_webpage(
                state.workspace.store,
                tmp_path / "ws_acq" / "corpus",
                "http://127.0.0.1:8765/api/health",
            )

        # Desktop acquisition toolset finds the ingested webpage with clickable source_ref
        tools = {t.spec.name: t for t in build_desktop_acquisition_tools(state)}
        assert set(tools.keys()) == {
            "list_repo_files",
            "read_repo_file",
            "search_repo_code",
            "search_corpus",
            "search_github",
            "attach_artifact",
            "search_arxiv",
            "ingest_arxiv",
            "fetch_webpage",
            "remember_preference",
            "ask_user",
            "sync_drift",
        }
        search_out = tools["search_corpus"].handler("human", {"query": "silent summary drift"})
        assert len(search_out["hits"]) >= 1
        assert search_out["hits"][0]["source_ref"].startswith("web_")
    finally:
        state.close()
