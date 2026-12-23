"""Tests for extended CapsuleContract and 3-tier CompositionValidator (L1/L2/L3)."""

from __future__ import annotations

import json

import pytest
from memcanvas.domain.errors import ContainmentCycleError, ContractValidationError
from memcanvas.domain.models import (
    CapsuleContract,
    ContractAssumption,
    ContractCaveat,
    ContractClaim,
    ContractConstraint,
)
from memcanvas.engine.lint import run_epistemic_lint
from memcanvas.workspace import MemCanvasWorkspace


def test_legacy_capsule_contract_deserializes_with_empty_defaults() -> None:
    legacy_json = json.dumps(
        {
            "purpose": "Legacy summary",
            "key_claims": [{"statement": "Claim 1", "evidence_node_ids": ["n1"]}],
            "caveats_and_assumptions": [{"condition": "Caveat 1", "source_node_ids": ["n2"]}],
            "open_questions": ["Q1"],
            "exported_node_ids": ["n1"],
        }
    )
    contract = CapsuleContract.model_validate_json(legacy_json)
    assert contract.purpose == "Legacy summary"
    assert contract.assumptions == []
    assert contract.constraints == []
    assert contract.dependencies == []


def test_pack_validates_assumption_and_constraint_node_refs_and_infers_deps() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "DB", canvas_id="db")
        _, rev = ws.canvas.upsert_node(
            "a1", "db", expected_rev=0, node_id="n_db", kind="module", title="SQLite"
        )
        cap_db, _ = ws.composition.pack_canvas(
            "a1",
            "db",
            CapsuleContract(
                purpose="DB layer",
                constraints=[
                    ContractConstraint(
                        statement="Single writer at a time",
                        domain="storage",
                        key="write_concurrency",
                        value="single_writer",
                        source_node_ids=["n_db"],
                    )
                ],
                exported_node_ids=["n_db"],
            ),
            expected_rev=rev,
            capsule_id="cap_db_v1",
        )

        # Invalid source_node_id in assumption must raise ContractValidationError
        ws.canvas.create_canvas("a1", "API", canvas_id="api")
        _, api_rev = ws.canvas.upsert_node(
            "a1", "api", expected_rev=0, node_id="n_api", kind="module", title="API"
        )
        with pytest.raises(ContractValidationError):
            ws.composition.pack_canvas(
                "a1",
                "api",
                CapsuleContract(
                    purpose="API layer",
                    assumptions=[
                        ContractAssumption(
                            statement="Assumes WAL mode",
                            source_node_ids=["missing_node"],
                        )
                    ],
                ),
                expected_rev=api_rev,
            )

        # Mounting cap_db_v1 onto API and packing API auto-populates dependencies
        _, api_rev = ws.composition.import_capsule("a1", "api", cap_db.id, expected_rev=api_rev)
        cap_api, _ = ws.composition.pack_canvas(
            "a1",
            "api",
            CapsuleContract(purpose="API uses DB", exported_node_ids=["n_api"]),
            expected_rev=api_rev,
            capsule_id="cap_api_v1",
        )
        assert len(cap_api.contract.dependencies) == 1
        dep = cap_api.contract.dependencies[0]
        assert dep.capsule_id == "cap_db_v1"
        assert dep.source_canvas_id == "db"
        assert dep.source_version == 1


def test_l1_diamond_version_skew_detected_and_clean_diamond_passes() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        # Upstream DB canvas with v1 and v2 capsules
        ws.canvas.create_canvas("a1", "DB", canvas_id="db")
        _, db_rev = ws.canvas.upsert_node(
            "a1", "db", expected_rev=0, node_id="n_db", kind="module", title="SQLite v1"
        )
        cap_db_v1, db_rev = ws.composition.pack_canvas(
            "a1",
            "db",
            CapsuleContract(purpose="DB v1", exported_node_ids=["n_db"]),
            expected_rev=db_rev,
            capsule_id="cap_db_v1",
        )
        _, db_rev = ws.canvas.upsert_node(
            "a1", "db", expected_rev=db_rev, node_id="n_db", kind="module", title="SQLite v2"
        )
        cap_db_v2, _ = ws.composition.pack_canvas(
            "a1",
            "db",
            CapsuleContract(purpose="DB v2", exported_node_ids=["n_db"]),
            expected_rev=db_rev,
            capsule_id="cap_db_v2",
        )

        # Service A depends on db@v1
        ws.canvas.create_canvas("a1", "Svc A", canvas_id="svc_a")
        _, a_rev = ws.composition.import_capsule("a1", "svc_a", cap_db_v1.id, expected_rev=0)
        cap_a, _ = ws.composition.pack_canvas(
            "a1", "svc_a", CapsuleContract(purpose="Svc A"), expected_rev=a_rev, capsule_id="cap_a"
        )

        # Service B depends on db@v2
        ws.canvas.create_canvas("a1", "Svc B", canvas_id="svc_b")
        _, b_rev = ws.composition.import_capsule("a1", "svc_b", cap_db_v2.id, expected_rev=0)
        cap_b, _ = ws.composition.pack_canvas(
            "a1", "svc_b", CapsuleContract(purpose="Svc B"), expected_rev=b_rev, capsule_id="cap_b"
        )

        # Parent app mounts both A (db@v1) and B (db@v2) -> DIAMOND_VERSION_SKEW
        ws.canvas.create_canvas("a1", "Root App", canvas_id="root")
        _, r_rev, findings1 = ws.composition.import_capsule_with_diagnostics(
            "a1", "root", cap_a.id, expected_rev=0
        )
        assert not any(f.code == "DIAMOND_VERSION_SKEW" for f in findings1)

        _, r_rev, findings2 = ws.composition.import_capsule_with_diagnostics(
            "a1", "root", cap_b.id, expected_rev=r_rev
        )
        skew = [f for f in findings2 if f.code == "DIAMOND_VERSION_SKEW"]
        assert len(skew) == 1
        assert skew[0].tier == "L1"
        assert skew[0].details["source_canvas_id"] == "db"
        assert skew[0].details["versions"] == [1, 2]
        assert set(skew[0].capsule_ids) == {"cap_a", "cap_b"}

        # Live epistemic lint also surfaces DIAMOND_VERSION_SKEW
        lint_res = run_epistemic_lint(ws, "a1", "root")
        assert any(f["code"] == "DIAMOND_VERSION_SKEW" for f in lint_res["findings"])

        # Clean diamond: Service C also depends on db@v2 -> no skew with Service B
        ws.canvas.create_canvas("a1", "Svc C", canvas_id="svc_c")
        _, c_rev = ws.composition.import_capsule("a1", "svc_c", cap_db_v2.id, expected_rev=0)
        cap_c, _ = ws.composition.pack_canvas(
            "a1", "svc_c", CapsuleContract(purpose="Svc C"), expected_rev=c_rev, capsule_id="cap_c"
        )
        ws.canvas.create_canvas("a1", "Clean Root", canvas_id="clean_root")
        _, cr_rev = ws.composition.import_capsule("a1", "clean_root", cap_b.id, expected_rev=0)
        _, cr_rev, clean_findings = ws.composition.import_capsule_with_diagnostics(
            "a1", "clean_root", cap_c.id, expected_rev=cr_rev
        )
        assert not any(f.code == "DIAMOND_VERSION_SKEW" for f in clean_findings)


def test_l2_constraint_conflict_unsatisfied_assumption_and_cycle_rejection() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "Storage", canvas_id="storage")
        _, s_rev = ws.canvas.upsert_node(
            "a1", "storage", expected_rev=0, node_id="n_s", kind="module", title="SQLite WAL"
        )
        cap_s, _ = ws.composition.pack_canvas(
            "a1",
            "storage",
            CapsuleContract(
                purpose="Storage design",
                constraints=[
                    ContractConstraint(
                        statement="SQLite WAL allows only one active write transaction",
                        domain="storage",
                        key="write_concurrency",
                        value="single_writer",
                        severity="hard",
                        source_node_ids=["n_s"],
                    )
                ],
                exported_node_ids=["n_s"],
            ),
            expected_rev=s_rev,
            capsule_id="cap_storage",
        )

        ws.canvas.create_canvas("a1", "Scheduler", canvas_id="scheduler")
        _, sch_rev = ws.canvas.upsert_node(
            "a1", "scheduler", expected_rev=0, node_id="n_q", kind="module", title="Workers"
        )
        cap_sch, _ = ws.composition.pack_canvas(
            "a1",
            "scheduler",
            CapsuleContract(
                purpose="Worker scheduler",
                assumptions=[
                    ContractAssumption(
                        statement="8 workers commit writes concurrently",
                        domain="storage",
                        key="write_concurrency",
                        expected_value="concurrent_writers",
                        required=True,
                        source_node_ids=["n_q"],
                    ),
                    ContractAssumption(
                        statement="Requires distributed lock provider",
                        domain="coordination",
                        key="lock_service",
                        required=True,
                        source_node_ids=["n_q"],
                    ),
                ],
                exported_node_ids=["n_q"],
            ),
            expected_rev=sch_rev,
            capsule_id="cap_scheduler",
        )

        ws.canvas.create_canvas("a1", "System", canvas_id="sys")
        _, sys_rev = ws.composition.import_capsule("a1", "sys", cap_s.id, expected_rev=0)
        _, sys_rev, findings = ws.composition.import_capsule_with_diagnostics(
            "a1", "sys", cap_sch.id, expected_rev=sys_rev
        )

        conflicts = [f for f in findings if f.code == "CONSTRAINT_KEY_CONFLICT"]
        assert len(conflicts) == 1
        assert conflicts[0].tier == "L2"
        assert conflicts[0].severity == "error"
        assert set(conflicts[0].capsule_ids) == {"cap_storage", "cap_scheduler"}

        unsat = [f for f in findings if f.code == "UNSATISFIED_ASSUMPTION"]
        assert len(unsat) == 1
        assert unsat[0].details["key"] == "lock_service"

        # Containment cycle still strictly rejected
        cap_sys, _ = ws.composition.pack_canvas(
            "a1", "sys", CapsuleContract(purpose="Sys"), expected_rev=sys_rev, capsule_id="cap_sys"
        )
        with pytest.raises(ContainmentCycleError):
            ws.composition.import_capsule("a1", "storage", cap_sys.id, expected_rev=1)


def test_l3_narrow_semantic_review_is_opt_in_and_graceful() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "A", canvas_id="ca")
        _, ra = ws.canvas.upsert_node(
            "a1", "ca", expected_rev=0, node_id="na", kind="claim", title="Streaming"
        )
        cap_a, _ = ws.composition.pack_canvas(
            "a1",
            "ca",
            CapsuleContract(
                purpose="Real-time model",
                key_claims=[
                    ContractClaim(
                        statement="Model streams token-by-token in real time",
                        evidence_node_ids=["na"],
                    )
                ],
                caveats_and_assumptions=[
                    ContractCaveat(condition="Latency < 50ms", source_node_ids=["na"])
                ],
            ),
            expected_rev=ra,
            capsule_id="cap_a",
        )

        ws.canvas.create_canvas("a1", "B", canvas_id="cb")
        _, rb = ws.canvas.upsert_node(
            "a1", "cb", expected_rev=0, node_id="nb", kind="claim", title="Full-input"
        )
        cap_b, _ = ws.composition.pack_canvas(
            "a1",
            "cb",
            CapsuleContract(
                purpose="Bidirectional encoder",
                constraints=[
                    ContractConstraint(
                        statement="Must receive full document before emitting output",
                        source_node_ids=["nb"],
                    )
                ],
            ),
            expected_rev=rb,
            capsule_id="cap_b",
        )

        ws.canvas.create_canvas("a1", "Main", canvas_id="main")
        _, rm = ws.composition.import_capsule("a1", "main", cap_a.id, expected_rev=0)
        _, rm = ws.composition.import_capsule("a1", "main", cap_b.id, expected_rev=rm)

        called = {"count": 0}

        def fake_reviewer(payloads: list[dict[str, object]]) -> list[dict[str, object]]:
            called["count"] += 1
            assert len(payloads) == 2
            return [
                {
                    "capsule_ids": ["cap_a", "cap_b"],
                    "severity": "error",
                    "message": "Real-time streaming claim conflicts with full-input requirement.",
                    "statements": [
                        "Model streams token-by-token in real time",
                        "Must receive full document before emitting output",
                    ],
                    "remediation": "Clarify chunked streaming window or switch to causal encoder.",
                }
            ]

        # Default validation never triggers L3
        default_findings = ws.composition.validate_composition(
            "a1", "main", semantic_reviewer=fake_reviewer
        )
        assert called["count"] == 0
        assert not any(f.tier == "L3" for f in default_findings)

        # Opt-in L3 triggers narrow reviewer
        l3_findings = ws.composition.validate_composition(
            "a1", "main", enable_semantic_review=True, semantic_reviewer=fake_reviewer
        )
        assert called["count"] == 1
        sem = [f for f in l3_findings if f.code == "SEMANTIC_CONTRACT_CONFLICT"]
        assert len(sem) == 1
        assert sem[0].tier == "L3"
        assert sem[0].severity == "error"
        assert set(sem[0].capsule_ids) == {"cap_a", "cap_b"}

        # Graceful fallback when L3 reviewer raises
        def broken_reviewer(_: list[dict[str, object]]) -> list[dict[str, object]]:
            raise RuntimeError("LLM timeout")

        fallback = ws.composition.validate_composition(
            "a1", "main", enable_semantic_review=True, semantic_reviewer=broken_reviewer
        )
        assert not any(f.tier == "L3" for f in fallback)


@pytest.mark.research
def test_memcanvas_backend_enable_contracts_ablation_toggle() -> None:
    from memcanvas_eval.backends.memcanvas_backend import MemCanvasBackend
    from memcanvas_eval.runtime.protocol import TaskState

    with MemCanvasWorkspace(":memory:") as ws:
        ws.canvas.create_canvas("a1", "DB", canvas_id="db")
        _, r1 = ws.canvas.upsert_node(
            "a1", "db", expected_rev=0, node_id="n1", kind="module", title="SQLite"
        )
        no_contracts = MemCanvasBackend(ws, name="modular_no_contracts", enable_contracts=False)
        res = no_contracts.execute_tool(
            "a1",
            "pack_canvas",
            {
                "canvas_id": "db",
                "expected_rev": r1,
                "contract": {
                    "purpose": "DB module",
                    "constraints": [
                        {
                            "statement": "Single writer only",
                            "domain": "storage",
                            "key": "write_concurrency",
                            "value": "single",
                        }
                    ],
                },
            },
        )
        assert res.ok
        cap = ws.store.get_capsule(res.data["capsule_id"])
        # Ablation strips contracts & disables linter while preserving modular snapshot
        assert cap.contract.constraints == []
        assert cap.lint_warnings == []
        compiled = no_contracts.compile_working_context(
            "a1", TaskState(task_id="t1", canvas_id="db", query="SQLite"), budget=1200
        )
        assert compiled.report is not None
        assert compiled.report.composition_findings == []
