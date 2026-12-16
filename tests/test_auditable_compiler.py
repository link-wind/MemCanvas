"""Tests for stratified ContextCompiler, CompilationReport, caching, and workspace routing."""

from __future__ import annotations

from memcanvas.domain.models import (
    CapsuleContract,
    ContractAssumption,
    ContractConstraint,
)
from memcanvas.workspace import MemCanvasWorkspace


def test_stratified_budget_protects_caveats_and_decisions_from_large_artifacts() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "Retrieval Design", canvas_id="ret")
        rev = 0
        # 1. Verbose high-keyword-overlap artifact that would dominate a flat greedy fill
        huge_body = " ".join(["benchmark latency throughput histogram"] * 90)
        _, rev = ws.canvas.upsert_node(
            "a1",
            "ret",
            expected_rev=rev,
            node_id="n_art",
            kind="artifact",
            title="Benchmark Latency Throughput Histogram Dump",
            content=huge_body,
        )
        # 2. Core decision
        _, rev = ws.canvas.upsert_node(
            "a1",
            "ret",
            expected_rev=rev,
            node_id="n_dec",
            kind="decision",
            title="Use SQLite WAL for local persistence",
            content="Single-file local storage with FTS5 indexing.",
        )
        # 3. Critical caveat linked via contradicts
        _, rev = ws.canvas.upsert_node(
            "a1",
            "ret",
            expected_rev=rev,
            node_id="n_cav",
            kind="evidence",
            title="Concurrent writer lock contention caveat",
            content="SQLite WAL fails with SQLITE_BUSY under >8 concurrent write workers.",
        )
        _, rev = ws.canvas.link_nodes(
            "a1",
            "ret",
            expected_rev=rev,
            src_ref="ret@HEAD:n_cav",
            dst_ref="ret@HEAD:n_dec",
            relation="qualifies",
            rationale="Write concurrency limit",
        )
        # 4. Proposed node MUST be excluded by default
        _, rev = ws.canvas.upsert_node(
            "a1",
            "ret",
            expected_rev=rev,
            node_id="n_prop",
            kind="decision",
            title="Unreviewed experimental shard proposal",
            content="Do not include until approved.",
            status="proposed",
        )

        # Tight budget cannot fit the huge artifact + decision + caveat all together
        compiled = ws.compiler.compile(
            "a1",
            "ret",
            query="benchmark latency throughput histogram",
            token_budget=220,
        )
        assert compiled.estimated_tokens <= 220
        assert "ret@HEAD:n_cav" in compiled.included_refs
        assert "ret@HEAD:n_dec" in compiled.included_refs
        assert "ret@HEAD:n_art" in compiled.omitted_refs
        # Proposed node excluded from active compilation completely
        assert "ret@HEAD:n_prop" not in compiled.included_refs
        assert "ret@HEAD:n_prop" not in compiled.omitted_refs

        assert compiled.report is not None
        assert compiled.report.cache_hit is False
        decisions_by_id = {d.node_id: d for d in compiled.report.node_decisions}
        assert decisions_by_id["n_cav"].decision == "included"
        assert decisions_by_id["n_cav"].bucket == "caveats_and_conflicts"
        assert decisions_by_id["n_dec"].decision == "included"
        assert decisions_by_id["n_art"].decision == "omitted"
        assert decisions_by_id["n_art"].reason == "token_budget_exceeded"
        assert any(
            b.bucket == "caveats_and_conflicts" and b.tokens > 0 for b in compiled.report.buckets
        )


def test_compiler_cache_hits_on_unchanged_rev_and_invalidates_on_mutation() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "App", canvas_id="app")
        _, rev = ws.canvas.upsert_node(
            "a1", "app", expected_rev=0, node_id="n1", kind="module", title="Gateway"
        )

        first = ws.compiler.compile("a1", "app", query="gateway", token_budget=1200)
        assert first.report is not None
        assert first.report.cache_hit is False

        second = ws.compiler.compile("a1", "app", query="gateway", token_budget=1200)
        assert second.report is not None
        assert second.report.cache_hit is True
        assert second.text == first.text

        # Mutate canvas -> working_rev increments -> cache automatically invalidates
        _, rev = ws.canvas.upsert_node(
            "a1", "app", expected_rev=rev, node_id="n2", kind="decision", title="Use HTTP/2"
        )
        third = ws.compiler.compile("a1", "app", query="gateway", token_budget=1200)
        assert third.report is not None
        assert third.report.cache_hit is False
        assert "app@HEAD:n2" in third.included_refs


def test_compiler_surfaces_cross_capsule_composition_conflicts_in_text_and_report() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "Storage", canvas_id="st")
        _, rs = ws.canvas.upsert_node(
            "a1", "st", expected_rev=0, node_id="ns", kind="module", title="SQLite"
        )
        cap_s, _ = ws.composition.pack_canvas(
            "a1",
            "st",
            CapsuleContract(
                purpose="Storage",
                constraints=[
                    ContractConstraint(
                        statement="Single writer only",
                        domain="storage",
                        key="write_concurrency",
                        value="single_writer",
                        source_node_ids=["ns"],
                    )
                ],
            ),
            expected_rev=rs,
            capsule_id="cap_st",
        )
        ws.canvas.create_canvas("a1", "Worker", canvas_id="wk")
        _, rw = ws.canvas.upsert_node(
            "a1", "wk", expected_rev=0, node_id="nw", kind="module", title="Pool"
        )
        cap_w, _ = ws.composition.pack_canvas(
            "a1",
            "wk",
            CapsuleContract(
                purpose="Workers",
                assumptions=[
                    ContractAssumption(
                        statement="Parallel writers",
                        domain="storage",
                        key="write_concurrency",
                        expected_value="parallel_writers",
                        source_node_ids=["nw"],
                    )
                ],
            ),
            expected_rev=rw,
            capsule_id="cap_wk",
        )
        ws.canvas.create_canvas("a1", "Root", canvas_id="root")
        _, rr = ws.composition.import_capsule("a1", "root", cap_s.id, expected_rev=0)
        _, rr = ws.composition.import_capsule("a1", "root", cap_w.id, expected_rev=rr)

        compiled = ws.compiler.compile("a1", "root", query="storage worker", token_budget=1500)
        assert "## Composition Conflicts" in compiled.text
        assert "CONSTRAINT_KEY_CONFLICT" in compiled.text
        assert compiled.report is not None
        assert any(
            f.code == "CONSTRAINT_KEY_CONFLICT" for f in compiled.report.composition_findings
        )


def test_route_and_compile_selects_relevant_canvas_and_enforces_scope_isolation() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("owner", "Billing Service", canvas_id="billing")
        ws.canvas.upsert_node(
            "owner",
            "billing",
            expected_rev=0,
            node_id="n_bill",
            kind="module",
            title="Stripe Webhook Ledger",
            content="Idempotent invoice settlement and webhook replay guard.",
        )

        ws.canvas.create_canvas("owner", "Secret HR Vault", canvas_id="secret_hr")
        ws.canvas.upsert_node(
            "owner",
            "secret_hr",
            expected_rev=0,
            node_id="n_hr",
            kind="decision",
            title="Executive Compensation Formula",
            content="Confidential stripe equity bonus table.",
        )

        ws.canvas.create_canvas("owner", "Media Pipeline", canvas_id="media")
        ws.canvas.upsert_node(
            "owner",
            "media",
            expected_rev=0,
            node_id="n_med",
            kind="module",
            title="HLS Transcoder",
            content="Adaptive bitrate video segment encoding.",
        )

        # Grant guest read ONLY on billing and media (NOT secret_hr)
        ws.scope.grant("guest", "billing", "read")
        ws.scope.grant("guest", "media", "read")

        # Query matching billing routes to billing
        routed = ws.compiler.route_and_compile("guest", "stripe webhook invoice", token_budget=1200)
        assert routed.canvas_id == "billing"
        assert "billing@HEAD:n_bill" in routed.included_refs
        assert routed.report is not None
        assert [r.canvas_id for r in routed.report.routed_canvases] == ["billing"]

        # Query targeting secret_hr MUST NOT leak unauthorized canvas to guest
        isolated = ws.compiler.route_and_compile(
            "guest", "executive compensation confidential equity", token_budget=1200
        )
        assert "secret_hr" not in isolated.text
        assert isolated.canvas_id != "secret_hr"
        assert isolated.report is not None
        assert all(r.canvas_id != "secret_hr" for r in isolated.report.routed_canvases)
