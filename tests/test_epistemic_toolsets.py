"""Graph edits, deterministic audits and desktop provenance ingestion."""

from __future__ import annotations

from pathlib import Path

import pytest
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_server.ingestion import html_to_markdown, ingest_webpage
from memcanvas_server.state import ServerState


def test_mutate_graph_temp_ids_and_epistemic_lint() -> None:
    ws = MemCanvasWorkspace(":memory:")
    from graph_actions import GraphActions
    backend = GraphActions(ws)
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

        assert chunks[0].source_ref.startswith("web_")
    finally:
        state.close()
