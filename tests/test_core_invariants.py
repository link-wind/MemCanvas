"""Core invariant and integration tests for memcanvas-core (Phase 1 MVP verification)."""

from __future__ import annotations

from pathlib import Path

import pytest
from memcanvas import (
    CapsuleContract,
    ContainmentCycleError,
    ContractCaveat,
    ContractClaim,
    ContractValidationError,
    EventRecord,
    InvalidReferenceError,
    MemCanvasWorkspace,
    NodeRef,
    NodeViewState,
    PermissionDeniedError,
    RevisionConflictError,
    SnapshotInUseError,
)


def test_persistence_restart_and_view_state_isolation(tmp_path: Path) -> None:
    db_file = tmp_path / "workspace.db"
    events_seen: list[EventRecord] = []

    with MemCanvasWorkspace(db_file) as ws:
        ws.store.subscribe_events(events_seen.append)
        cvs = ws.canvas.create_canvas("researcher", "Graph Memory Survey", canvas_id="lit_graph")
        n1, rev = ws.canvas.upsert_node(
            "researcher",
            cvs.id,
            expected_rev=0,
            node_id="n_ev1",
            kind="evidence",
            title="Zettelkasten Graph Indexing Latency",
            content="Paper X reports sub-20ms retrieval up to 5k nodes using incremental links.",
            source_ref="arxiv:2502.12110#sec4.1",
        )
        assert rev == 1

        # UI coordinate updates must NEVER increment semantic working_rev!
        ws.canvas.upsert_view_state(
            "researcher",
            NodeViewState(
                canvas_id=cvs.id,
                node_id=n1.id,
                x=240.5,
                y=120.0,
                pinned_by_user=True,
            ),
        )
        assert ws.canvas.get_canvas("researcher", cvs.id).working_rev == 1
        assert len(events_seen) == 2

    # Reopen from disk to verify persistence and FTS5 recovery.
    with MemCanvasWorkspace(db_file) as ws2:
        reloaded = ws2.canvas.get_canvas("researcher", "lit_graph")
        assert reloaded.working_rev == 1
        hits = ws2.canvas.search("researcher", "incremental retrieval latency")
        assert len(hits) == 1
        assert hits[0][0].id == "n_ev1"

        views = ws2.store.list_view_states("lit_graph")
        assert len(views) == 1
        assert views[0].pinned_by_user is True
        assert views[0].x == 240.5


def test_optimistic_concurrency_rejects_stale_revision() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        cvs = ws.canvas.create_canvas("agent_a", "Auth & Privacy Papers", canvas_id="lit_auth")
        _, rev1 = ws.canvas.upsert_node(
            "agent_a", cvs.id, expected_rev=0, node_id="n1", kind="claim", title="Initial Claim"
        )
        assert rev1 == 1

        with pytest.raises(RevisionConflictError) as exc_info:
            ws.canvas.upsert_node(
                "agent_a",
                cvs.id,
                expected_rev=0,  # stale!
                node_id="n2",
                kind="claim",
                title="Stale Write",
            )
        assert exc_info.value.expected_rev == 0
        assert exc_info.value.actual_rev == 1


def test_agent_pack_lints_undisclosed_contradictions_and_qualifiers_and_freezes_snapshot() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        cvs = ws.canvas.create_canvas("worker_a", "Retrieval Methods", canvas_id="lit_ret")
        _, rev = ws.canvas.upsert_node(
            "worker_a",
            cvs.id,
            expected_rev=0,
            node_id="n_claim",
            kind="claim",
            title="Method Alpha achieves 92% recall",
            content="Method Alpha outperforms BM25 across synthetic multi-hop queries.",
        )
        _, rev = ws.canvas.upsert_node(
            "worker_a",
            cvs.id,
            expected_rev=rev,
            node_id="n_caveat",
            kind="evidence",
            title="Hidden Scalability Caveat",
            content=(
                "Method Alpha requires full corpus re-embedding whenever graph exceeds 10k nodes."
            ),
            source_ref="sim_paper_04#sec5.2",
        )
        _, rev = ws.canvas.upsert_node(
            "worker_a",
            cvs.id,
            expected_rev=rev,
            node_id="n_refute",
            kind="evidence",
            title="Refutation under Noisy Labels",
            content="Paper 09 refutes Alpha under 15% citation noise; recall drops to 58%.",
            source_ref="sim_paper_09#table3",
        )
        _, rev = ws.canvas.link_nodes(
            "worker_a",
            cvs.id,
            expected_rev=rev,
            src_ref="lit_ret@HEAD:n_caveat",
            dst_ref="lit_ret@HEAD:n_claim",
            relation="qualifies",
            rationale="Only valid below 10k nodes without incremental updates",
        )
        _, rev = ws.canvas.link_nodes(
            "worker_a",
            cvs.id,
            expected_rev=rev,
            src_ref="lit_ret@HEAD:n_refute",
            dst_ref="lit_ret@HEAD:n_claim",
            relation="contradicts",
            rationale="Fails under noisy citation graphs",
        )

        # Invalid contract referencing nonexistent node must fail before snapshotting.
        with pytest.raises(ContractValidationError):
            ws.composition.pack_canvas(
                "worker_a",
                cvs.id,
                CapsuleContract(
                    purpose="Bad contract",
                    exported_node_ids=["nonexistent_node"],
                ),
                expected_rev=rev,
            )

        # Agent packs lazily without mentioning n_caveat or n_refute!
        lazy_contract = CapsuleContract(
            purpose="Summarize Method Alpha retrieval performance",
            key_claims=[
                ContractClaim(
                    statement="Method Alpha reaches 92% recall on multi-hop tasks",
                    evidence_node_ids=["n_claim"],
                )
            ],
            exported_node_ids=["n_claim"],
        )
        cap, rev = ws.composition.pack_canvas("worker_a", cvs.id, lazy_contract, expected_rev=rev)
        assert cap.source_version == 1

        warning_codes = {w.code for w in cap.lint_warnings}
        assert "UNREPORTED_QUALIFIER" in warning_codes
        assert "UNREPORTED_CONTRADICTION" in warning_codes
        assert "lit_ret@v1:n_caveat" in cap.system_caveat_refs
        assert "lit_ret@v1:n_refute" in cap.system_caveat_refs
        assert "scalability" in cap.detail_index

        # Frozen snapshot edges must pin @HEAD to @v1 and remain immune to future edits.
        snap = ws.store.get_snapshot(cvs.id, 1)
        assert all(NodeRef.parse(e.src_ref).version == 1 for e in snap.edges)

        ws.canvas.upsert_node(
            "worker_a",
            cvs.id,
            expected_rev=rev,
            node_id="n_claim",
            kind="claim",
            title="MUTATED WORKING TITLE",
            content="Changed after pack",
        )
        assert (
            ws.store.get_snapshot_node(cvs.id, 1, "n_claim").title
            == "Method Alpha achieves 92% recall"
        )

        # Referenced snapshot cannot be deleted.
        with pytest.raises(SnapshotInUseError):
            ws.store.delete_snapshot(cvs.id, 1)


def test_two_level_recursive_composition_dag_cycle_and_conflict_aware_expand() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        # Level 1: Canvas A (Primitive evidence)
        ca = ws.canvas.create_canvas("coord", "Base Benchmarks", canvas_id="cvs_a")
        _, ra = ws.canvas.upsert_node(
            "coord",
            ca.id,
            expected_rev=0,
            node_id="a_ev1",
            kind="evidence",
            title="Split Leakage Bug in Bench-X",
            content="Bench-X v1 leaks test citations into training templates; must use v2 split.",
            source_ref="paper_bench#sec2",
        )
        cap_a, _ = ws.composition.pack_canvas(
            "coord",
            ca.id,
            CapsuleContract(
                purpose="Benchmark protocol pitfalls",
                caveats_and_assumptions=[
                    ContractCaveat(condition="Must use Bench-X v2 split", source_node_ids=["a_ev1"])
                ],
                exported_node_ids=["a_ev1"],
            ),
            expected_rev=ra,
        )

        # Level 2: Canvas B imports Capsule A and adds synthesis claim
        cb = ws.canvas.create_canvas("coord", "Evaluation Synthesis", canvas_id="cvs_b")
        _, rb = ws.composition.import_capsule(
            "coord", cb.id, cap_a.id, expected_rev=0, node_id="b_imp_a"
        )
        _, rb = ws.canvas.upsert_node(
            "coord",
            cb.id,
            expected_rev=rb,
            node_id="b_claim",
            kind="claim",
            title="Use Bench-X for Long-Horizon Evaluation",
            content="Bench-X covers 3-hop citation tracking.",
        )
        cap_b, _ = ws.composition.pack_canvas(
            "coord",
            cb.id,
            CapsuleContract(
                purpose="Evaluation synthesis importing benchmark details",
                key_claims=[
                    ContractClaim(
                        statement="Use Bench-X for 3-hop tracking",
                        evidence_node_ids=["b_claim"],
                    )
                ],
                exported_node_ids=["b_claim", "b_imp_a"],
            ),
            expected_rev=rb,
        )

        # Level 3: Canvas C imports Capsule B
        cc = ws.canvas.create_canvas("coord", "Final Research Proposal", canvas_id="cvs_c")
        _, rc = ws.composition.import_capsule(
            "coord", cc.id, cap_b.id, expected_rev=0, node_id="c_imp_b"
        )
        cap_c, _ = ws.composition.pack_canvas(
            "coord",
            cc.id,
            CapsuleContract(purpose="Top-level proposal", exported_node_ids=["c_imp_b"]),
            expected_rev=rc,
        )

        # Cycle checks: self-import and 3-hop cycle C -> B -> A -> C must be rejected!
        with pytest.raises(ContainmentCycleError):
            ws.composition.import_capsule(
                "coord",
                ca.id,
                cap_a.id,
                expected_rev=ws.canvas.get_canvas("coord", ca.id).working_rev,
            )

        with pytest.raises(ContainmentCycleError) as cyc_exc:
            ws.composition.import_capsule(
                "coord",
                ca.id,
                cap_c.id,
                expected_rev=ws.canvas.get_canvas("coord", ca.id).working_rev,
            )
        assert "cvs_a" in cyc_exc.value.cycle_path
        assert "cvs_c" in cyc_exc.value.cycle_path

        # Recursive 2-level expansion from Capsule B should penetrate into Capsule A.
        expanded = ws.composition.expand_capsule(
            "coord",
            cap_b.id,
            query="Bench-X leakage split",
            token_budget=1000,
            max_depth=2,
            via_canvas_id=cc.id,
        )
        assert expanded.depth_reached == 2
        returned_ids = {n.id for n in expanded.nodes}
        assert "b_claim" in returned_ids
        assert "a_ev1" in returned_ids
        assert cap_a.id in expanded.visited_capsules

        # Strict tiny budget must truncate and report omitted nodes explicitly.
        tiny = ws.composition.expand_capsule(
            "coord",
            cap_b.id,
            query="Bench-X",
            token_budget=18,
            max_depth=2,
            via_canvas_id=cc.id,
        )
        assert tiny.estimated_tokens <= 18
        assert len(tiny.omitted_node_ids) >= 1
        assert any("omitted" in w.lower() for w in tiny.warnings)


def test_context_compiler_hints_and_uncovered_dependency_warnings() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        src = ws.canvas.create_canvas("coord", "Compute Limits", canvas_id="cvs_compute")
        _, r = ws.canvas.upsert_node(
            "coord",
            src.id,
            expected_rev=0,
            node_id="n_gpu",
            kind="evidence",
            title="VRAM Ceiling Constraint",
            content=(
                "Single A100 80GB cannot run full-graph reranking beyond 12k tokens latency SLA."
            ),
            source_ref="sys_spec#1",
        )
        cap, _ = ws.composition.pack_canvas(
            "coord",
            src.id,
            CapsuleContract(purpose="Hardware budget overview", exported_node_ids=[]),
            expected_rev=r,
        )

        target = ws.canvas.create_canvas("coord", "Experiment Plan", canvas_id="cvs_plan")
        _, rt = ws.composition.import_capsule(
            "coord", target.id, cap.id, expected_rev=0, node_id="imp_compute"
        )
        _, rt = ws.canvas.upsert_node(
            "coord",
            target.id,
            expected_rev=rt,
            node_id="q1",
            kind="question",
            title="Can we run full-graph reranking within VRAM latency SLA?",
            content="Need to verify GPU ceiling before choosing reranker.",
        )
        _, rt = ws.canvas.upsert_node(
            "coord",
            target.id,
            expected_rev=rt,
            node_id="n_huge",
            kind="evidence",
            title="Very long background appendix",
            content=" ".join(["background"] * 250),
        )
        _, rt = ws.canvas.link_nodes(
            "coord",
            target.id,
            expected_rev=rt,
            src_ref="cvs_plan@HEAD:q1",
            dst_ref="cvs_plan@HEAD:n_huge",
            relation="depends_on",
        )

        compiled = ws.compiler.compile(
            "coord",
            target.id,
            query="reranking VRAM latency",
            token_budget=180,
        )
        assert compiled.estimated_tokens <= 180
        # Expansion hint should detect hidden VRAM node inside imported capsule!
        assert len(compiled.expansion_hints) == 1
        assert "n_gpu" in compiled.expansion_hints[0].candidate_node_ids
        # Huge background node should be omitted and flagged as uncovered dependency.
        assert "cvs_plan@HEAD:n_huge" in compiled.omitted_refs
        assert any("cvs_plan@HEAD:n_huge" in w for w in compiled.warnings)


def test_multi_agent_scope_isolation_and_transitive_capsule_read() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        # Two workers own separate canvases and write independently.
        c_db = ws.canvas.create_canvas("worker_db", "Storage Literature", canvas_id="w_db")
        c_eval = ws.canvas.create_canvas("worker_eval", "Eval Literature", canvas_id="w_eval")

        _, r_db = ws.canvas.upsert_node(
            "worker_db", c_db.id, expected_rev=0, node_id="db1", kind="evidence", title="WAL Fact"
        )
        _, r_eval = ws.canvas.upsert_node(
            "worker_eval",
            c_eval.id,
            expected_rev=0,
            node_id="ev1",
            kind="evidence",
            title="F1 Metric",
        )

        # Cross-scope reads and writes must fail!
        with pytest.raises(PermissionDeniedError):
            ws.canvas.list_working_nodes("worker_eval", c_db.id)
        with pytest.raises(PermissionDeniedError):
            ws.canvas.upsert_node(
                "worker_eval", c_db.id, expected_rev=r_db, kind="claim", title="Unauthorized edit"
            )
        # Search only returns authorized canvases.
        assert ws.canvas.search("worker_eval", "WAL") == []

        # Worker DB packs capsule; Coordinator has read access to import into shared proposal.
        cap_db, _ = ws.composition.pack_canvas(
            "worker_db",
            c_db.id,
            CapsuleContract(purpose="Storage findings", exported_node_ids=["db1"]),
            expected_rev=r_db,
        )
        ws.scope.grant("coordinator", c_db.id, "read")
        c_prop = ws.canvas.create_canvas("coordinator", "Joint Proposal", canvas_id="prop")
        imp_node, r_prop = ws.composition.import_capsule(
            "coordinator", c_prop.id, cap_db.id, expected_rev=0
        )

        # Grant reviewer read access ONLY to Joint Proposal -> can expand imported capsule via prop,
        # but still cannot read worker_db's live working canvas!
        ws.scope.grant("reviewer", c_prop.id, "read")
        expanded = ws.composition.expand_capsule(
            "reviewer", cap_db.id, query="WAL", via_canvas_id=c_prop.id
        )
        assert any(n.id == "db1" for n in expanded.nodes)

        with pytest.raises(PermissionDeniedError):
            ws.canvas.list_working_nodes("reviewer", c_db.id)

        # Unauthorized outsider cannot expand even with via_canvas_id.
        with pytest.raises(PermissionDeniedError):
            ws.composition.expand_capsule(
                "outsider", cap_db.id, query="WAL", via_canvas_id=c_prop.id
            )

        # Cross-canvas HEAD edge must be rejected (must pin @vN).
        with pytest.raises(InvalidReferenceError):
            ws.canvas.link_nodes(
                "coordinator",
                c_prop.id,
                expected_rev=r_prop,
                src_ref=f"prop@HEAD:{imp_node.id}",
                dst_ref="w_db@HEAD:db1",
                relation="cites",
            )

        # Cross-canvas immutable snapshot edge (@v1) succeeds!
        edge, r_prop = ws.canvas.link_nodes(
            "coordinator",
            c_prop.id,
            expected_rev=r_prop,
            src_ref=f"prop@HEAD:{imp_node.id}",
            dst_ref="w_db@v1:db1",
            relation="cites",
            rationale="Citing frozen WAL evidence inside imported capsule",
        )
        assert edge.dst_ref == "w_db@v1:db1"
        assert r_prop == 2


def test_four_hop_recursive_caveat_propagation_frontier_and_supersedes_lint() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        # Hop 1: Shore-v2 supersedes Shore-v1; contract exports BOTH IDs without citing Shore-v2
        # in key_claims or caveats_and_assumptions -> linter must still catch it!
        c1 = ws.canvas.create_canvas("builder", "Hop 1", canvas_id="h1")
        _, r1 = ws.canvas.upsert_nodes_batch(
            "builder",
            c1.id,
            expected_rev=0,
            nodes=[
                {
                    "node_id": "v1",
                    "kind": "claim",
                    "title": "Shore-v1",
                    "content": "Legacy replay protocol.",
                },
                {
                    "node_id": "v2",
                    "kind": "evidence",
                    "title": "Shore-v2",
                    "content": "Mandatory replacement avoiding burst leakage.",
                },
            ],
        )
        _, r1 = ws.canvas.link_nodes(
            "builder",
            c1.id,
            expected_rev=r1,
            src_ref="h1@HEAD:v2",
            dst_ref="h1@HEAD:v1",
            relation="supersedes",
            rationale="Shore-v2 replaces Shore-v1",
        )
        cap1, _ = ws.composition.pack_canvas(
            "builder",
            c1.id,
            CapsuleContract(
                purpose="Replay summary",
                key_claims=[ContractClaim(statement="Shore-v1 overview", evidence_node_ids=["v1"])],
                exported_node_ids=["v1", "v2"],
            ),
            expected_rev=r1,
            capsule_id="cap_h1",
        )
        assert any(w.code == "SUPERSEDED_NODE_EXPORTED" for w in cap1.lint_warnings)
        assert "h1@v1:v2" in cap1.system_caveat_refs

        # Build Hop 2 -> Hop 3 -> Hop 4 chain
        prev_cap = cap1
        for hop in (2, 3, 4):
            cid = f"h{hop}"
            cvs = ws.canvas.create_canvas("builder", f"Hop {hop}", canvas_id=cid)
            _, r = ws.composition.import_capsule(
                "builder", cvs.id, prev_cap.id, expected_rev=0, node_id=f"imp_h{hop - 1}"
            )
            _, r = ws.canvas.upsert_node(
                "builder",
                cvs.id,
                expected_rev=r,
                node_id=f"n{hop}",
                kind="claim",
                title=f"Stage {hop}",
                content=f"Derived stage {hop} finding.",
            )
            prev_cap, _ = ws.composition.pack_canvas(
                "builder",
                cvs.id,
                CapsuleContract(purpose=f"Stage {hop} contract", exported_node_ids=[f"n{hop}"]),
                expected_rev=r,
                capsule_id=f"cap_h{hop}",
            )

        # Proposition 1 recursive propagation: cap_h4 carries h1's system_caveat_refs & deep terms!
        assert "h1@v1:v2" in prev_cap.system_caveat_refs
        assert "leakage" in prev_cap.detail_index

        root = ws.canvas.create_canvas("builder", "Root Composition", canvas_id="root_comp")
        ws.composition.import_capsule("builder", root.id, prev_cap.id, expected_rev=0)
        ws.scope.grant("composer", root.id, "read")

        # Expanding cap_h4 at max_depth=2 must surface cap_h2 at the frontier with a warning.
        exp_d2 = ws.composition.expand_capsule(
            "composer", "cap_h4", query="leakage", token_budget=2000, max_depth=2
        )
        assert exp_d2.depth_reached == 2
        assert any("cap_h2" in w for w in exp_d2.warnings)

        # Composer can drill directly into cap_h2 even passing intermediate via_canvas_id="h3"
        # or omitting via_canvas_id, while outsider remains blocked!
        exp_deep = ws.composition.expand_capsule(
            "composer",
            "cap_h2",
            query="leakage",
            token_budget=2000,
            max_depth=2,
            via_canvas_id="h3",
        )
        assert any(n.id == "v2" for n in exp_deep.nodes)

        with pytest.raises(PermissionDeniedError):
            ws.composition.expand_capsule("outsider", "cap_h2", query="leakage")


def test_trace_impact_exact_dag_scope_and_version_staleness() -> None:
    """Proposition 2: trace_impact returns exact minimal downstream DAG wake set."""
    with MemCanvasWorkspace(":memory:") as ws:
        def _mk_and_pack(
            cid: str, imports: list[str], *, node_id: str = "n1", ver_tag: str = "v1"
        ) -> str:
            existing = {c.id for c in ws.store.list_canvases()}
            if cid not in existing:
                ws.canvas.create_canvas("b", cid, canvas_id=cid)
            rev = ws.canvas.get_canvas("b", cid).working_rev
            for idx, cap_id in enumerate(imports):
                _, rev = ws.composition.import_capsule(
                    "b", cid, cap_id, expected_rev=rev, node_id=f"imp_{idx}_{ver_tag}"
                )
            _, rev = ws.canvas.upsert_node(
                "b", cid, expected_rev=rev, node_id=node_id, kind="claim", title=f"{cid} {ver_tag}"
            )
            cap, _ = ws.composition.pack_canvas(
                "b",
                cid,
                CapsuleContract(purpose=f"{cid} {ver_tag}", exported_node_ids=[node_id]),
                expected_rev=rev,
            )
            return cap.id

        # Diamond: a -> b, a -> c, b -> d, c -> d; plus isolated leaf u and separate chain x -> y
        cap_a_v1 = _mk_and_pack("a", [])
        cap_b = _mk_and_pack("b", [cap_a_v1])
        cap_c = _mk_and_pack("c", [cap_a_v1])
        _mk_and_pack("d", [cap_b, cap_c])
        _mk_and_pack("u", [])
        cap_x = _mk_and_pack("x", [])
        _mk_and_pack("y", [cap_x])

        # Updating a wakes b, c, d ONCE each in topological order (b, c before d); u, x, y sleep!
        impact_a = ws.composition.trace_impact("a")
        assert set(impact_a) == {"b", "c", "d"}
        assert len(impact_a) == 3
        assert impact_a.index("b") < impact_a.index("d")
        assert impact_a.index("c") < impact_a.index("d")

        # Mid-DAG update at b wakes ONLY d (not upstream a, not sibling c, not u/x/y)
        assert ws.composition.trace_impact("b") == ["d"]

        # Isolated update at u or sink d wakes ZERO downstream canvases
        assert ws.composition.trace_impact("u") == []
        assert ws.composition.trace_impact("d") == []

        # Multi-version upgrade: a publishes v2, c upgrades to v2 while b remains at v1
        cap_a_v2 = _mk_and_pack("a", [], ver_tag="v2")
        c_rev = ws.canvas.get_canvas("b", "c").working_rev
        ws.composition.import_capsule("b", "c", cap_a_v2, expected_rev=c_rev, node_id="imp_a_v2")
        assert ws.composition.trace_impact("a", only_stale_against_version=2) == ["b", "d"]

        # Once b also upgrades to v2, nobody is stale against v2
        b_rev = ws.canvas.get_canvas("b", "b").working_rev
        ws.composition.import_capsule("b", "b", cap_a_v2, expected_rev=b_rev, node_id="imp_a_v2")
        assert ws.composition.trace_impact("a", only_stale_against_version=2) == []

        # Publishing a@v3 makes both b and c stale again -> wakes b, c, d
        _mk_and_pack("a", [], ver_tag="v3")
        impact_v3 = ws.composition.trace_impact("a", only_stale_against_version=3)
        assert set(impact_v3) == {"b", "c", "d"}
        assert impact_v3.index("b") < impact_v3.index("d")
        assert impact_v3.index("c") < impact_v3.index("d")
