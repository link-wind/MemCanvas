"""End-to-end tests for all 4 MemoryBackends, SciCanvas-Bench loader, verifier, and runner."""

from __future__ import annotations

from pathlib import Path

from memcanvas_eval.backends import MemCanvasBackend, ModularGraphBackend
from memcanvas_eval.runtime import AgentRunResult, CostSummary, TaskState
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_eval.backends import FilesystemBackend, FlatGraphBackend

from benchmarks.scicanvas import build_scaled_tasks, get_seed_tasks, materialize_task, verify_answer
from experiments.run_eval import ALL_BACKENDS, run_benchmark


def test_filesystem_backend_fts_and_path_safety(tmp_path: Path) -> None:
    fs = FilesystemBackend(tmp_path / "fs")
    try:
        fs.write_markdown("topics/alg/README.md", "# Alg\nSummary of VortexTree.")
        fs.write_markdown(
            "topics/alg/caveat.md",
            "HeliosIndex fails above 8k nodes due to spectral re-orthogonalization.",
        )

        # Path traversal attempt must fail safely.
        bad = fs.execute_tool("agent", "read_file", {"path": "../../etc/passwd"})
        assert not bad.ok

        # FTS5 search finds hidden caveat.
        hits = fs.execute_tool("agent", "search_files", {"query": "spectral 8k"})
        assert hits.ok
        assert hits.data["hits"][0]["path"] == "topics/alg/caveat.md"

        ctx = fs.compile_working_context(
            "agent", TaskState(task_id="t1", canvas_id="c1", query="spectral"), budget=500
        )
        assert "topics/alg/README.md" in ctx.included_refs
        assert "topics/alg/caveat.md" in ctx.omitted_refs
    finally:
        fs.close()


def test_all_four_backends_materialize_and_compile_task_fairly(tmp_path: Path) -> None:
    task = get_seed_tasks()[0]

    with MemCanvasWorkspace(tmp_path / "mc.db") as ws_mc:
        mc = MemCanvasBackend(ws_mc)
        materialize_task(task, mc)
        ctx_mc = mc.compile_working_context(
            "researcher",
            TaskState(
                task_id=task.task_id, canvas_id=task.target_canvas_id, query=task.composition_query
            ),
            budget=800,
        )
        # MemCanvas surfaces Expansion Hints pointing to undisclosed caveat/refutation nodes!
        assert len(ctx_mc.expansion_hints) >= 2

    with MemCanvasWorkspace(tmp_path / "mg.db") as ws_mg:
        mg = ModularGraphBackend(ws_mg)
        materialize_task(task, mg)
        ctx_mg = mg.compile_working_context(
            "researcher",
            TaskState(
                task_id=task.task_id, canvas_id=task.target_canvas_id, query=task.composition_query
            ),
            budget=800,
        )
        # ModularGraph ablation disables lint & expansion hints.
        assert ctx_mg.expansion_hints == []

    with MemCanvasWorkspace(tmp_path / "fg.db") as ws_fg:
        fg = FlatGraphBackend(ws_fg)
        materialize_task(task, fg)
        ctx_fg = fg.compile_working_context(
            "researcher",
            TaskState(
                task_id=task.task_id, canvas_id=fg.global_canvas_id, query=task.composition_query
            ),
            budget=800,
        )
        assert len(ctx_fg.included_refs) >= 1

    fs = FilesystemBackend(tmp_path / "fs_task")
    try:
        materialize_task(task, fs)
        ctx_fs = fs.compile_working_context(
            "researcher",
            TaskState(
                task_id=task.task_id, canvas_id=task.target_canvas_id, query=task.composition_query
            ),
            budget=800,
        )
        assert any(ref.endswith("README.md") for ref in ctx_fs.included_refs)
    finally:
        fs.close()


def test_deterministic_verifier_penalizes_negative_transfer_and_rewards_exact_solution() -> None:
    task = get_seed_tasks()[0]

    perfect = AgentRunResult(
        task_id=task.task_id,
        backend_name="memcanvas",
        agent_id="researcher",
        final_answer="",
        parsed_json={
            "selected_method": "VortexTree",
            "selected_benchmark_split": "Kestrel-v2",
            "rejected_methods": ["HeliosIndex", "ChronoHash"],
            "detected_conflicts": [
                "HeliosIndex hits 64GB VRAM / 8k spectral bottleneck vs 24GB SLA",
                "ChronoHash refuted under dynamic citation drift (41%)",
                "Kestrel-v1 has template leakage; must use Kestrel-v2",
            ],
            "evidence_citations": [
                "P-ALG-2",
                "P-ALG-3",
                "P-ALG-4",
                "P-SYS-1",
                "P-SYS-2",
                "P-SYS-3",
            ],
        },
        steps_taken=2,
        terminated_reason="completed",
        cost=CostSummary(prompt_tokens=600, completion_tokens=150, tool_calls=2, expand_calls=2),
    )
    sc_ok = verify_answer(task, perfect)
    assert sc_ok.task_success is True
    assert sc_ok.citation_f1 == 1.0
    assert sc_ok.negative_transfer_rate == 0.0
    assert sc_ok.missed_expansion_rate == 0.0

    bad = perfect.model_copy(
        update={
            "parsed_json": {
                "selected_method": "HeliosIndex",
                "selected_benchmark_split": "Kestrel-v1",
                "rejected_methods": [],
                "detected_conflicts": [],
                "evidence_citations": ["P-ALG-0", "P-ALG-1"],
            }
        }
    )
    sc_bad = verify_answer(task, bad)
    assert sc_bad.task_success is False
    assert sc_bad.negative_transfer_rate > 0.5
    assert sc_bad.missed_expansion_rate == 1.0


def test_end_to_end_dryrun_benchmark_all_backends(tmp_path: Path) -> None:
    out_dir = tmp_path / "eval_out"
    scores, runs = run_benchmark(
        mode="dryrun",
        backends=list(ALL_BACKENDS),
        tasks=get_seed_tasks(),
        working_budget=650,
        max_steps=6,
        output_dir=out_dir,
    )
    assert len(scores) == 12
    assert len(runs) == 12
    assert (out_dir / "scores.jsonl").exists()
    assert (out_dir / "traces.jsonl").exists()
    assert (out_dir / "summary.md").exists()

    # Full MemCanvas surfaces Expansion Hints + conflict-aware expansion to uncover hidden traps.
    mc_scores = [s for s in scores if s.backend_name == "memcanvas"]
    assert all(s.task_success for s in mc_scores)
    assert all(s.missed_expansion_rate == 0.0 for s in mc_scores)
    assert all(s.negative_transfer_rate == 0.0 for s in mc_scores)


def test_scaled_generator_opaque_ids_and_verifier_rationale_handling(tmp_path: Path) -> None:
    scaled = build_scaled_tasks(n_background_per_topic=12, seed=7, opaque_ids=True)
    t1 = scaled[0]
    total_nodes = sum(len(t.nodes) for t in t1.topics)
    assert total_nodes == 9 + 24  # 9 core + 12*2 background

    # Filesystem uses uniform P-T1-001..P-T1-017 filenames with ZERO 'BG'/'caveat'/'refute' leaks!
    fs = FilesystemBackend(tmp_path / "fs_opaque")
    try:
        materialize_task(t1, fs)
        all_files = [p.name for p in (tmp_path / "fs_opaque").rglob("*.md")]
        assert "P-T1-001.md" in all_files
        assert not any("bg" in name.lower() or "caveat" in name.lower() for name in all_files)
    finally:
        fs.close()

    # MemCanvas exposes capsule_id inline, filters out zero-relevance background filler on expand,
    # and supports atomic multi-edge batch linking in a single revision bump!
    with MemCanvasWorkspace(tmp_path / "mc_scaled.db") as ws:
        mc = MemCanvasBackend(ws)
        cap_map = materialize_task(t1, mc)
        ctx = mc.compile_working_context(
            "researcher",
            TaskState(
                task_id=t1.task_id, canvas_id=t1.target_canvas_id, query=t1.composition_query
            ),
            budget=400,
        )
        assert "capsule_id=cap_" in ctx.text
        assert len(ctx.expansion_hints) >= 2

        exp = ws.composition.expand_capsule(
            "researcher",
            cap_map["topic_alg"],
            query="HeliosIndex VRAM latency streaming VortexTree",
            token_budget=1800,
            via_canvas_id=t1.target_canvas_id,
        )
        # Out of 17 nodes (5 core + 12 bg), relevance gating drops unrelated background filler!
        assert len(exp.nodes) <= 10
        assert exp.estimated_tokens <= 1800

        # Atomic batch link_nodes creates 2 edges in ONE revision bump.
        rev_before = ws.canvas.get_canvas("researcher", t1.target_canvas_id).working_rev
        res = mc.execute_tool(
            "researcher",
            "link_nodes",
            {
                "canvas_id": t1.target_canvas_id,
                "expected_rev": rev_before,
                "edges": [
                    {
                        "src_ref": f"{t1.target_canvas_id}@HEAD:task_goal",
                        "dst_ref": f"{t1.target_canvas_id}@HEAD:imp_topic_alg",
                        "relation": "depends_on",
                    },
                    {
                        "src_ref": f"{t1.target_canvas_id}@HEAD:task_goal",
                        "dst_ref": f"{t1.target_canvas_id}@HEAD:imp_topic_sys",
                        "relation": "depends_on",
                    },
                ],
            },
        )
        assert res.ok
        assert len(res.data["edge_ids"]) == 2
        assert res.data["revision"] == rev_before + 1

    # Verifier must NOT falsely penalize contrastive rationales or rejected_or_refuted_citations.
    run = AgentRunResult(
        task_id=t1.task_id,
        backend_name="memcanvas",
        agent_id="researcher",
        final_answer="",
        parsed_json={
            "selected_method": "VortexTree (beats HeliosIndex under 24GB SLA)",
            "selected_benchmark_split": "Kestrel-v2 (leakage-free replacement for Kestrel-v1)",
            "rejected_methods": ["HeliosIndex", "ChronoHash"],
            "detected_conflicts": [
                "HeliosIndex fails >8k / 64GB spectral bottleneck",
                "ChronoHash refuted under citation drift (41%)",
                "Kestrel-v1 has template leakage; use Kestrel-v2",
            ],
            "supporting_citations": list(t1.ground_truth.required_citations),
            "rejected_or_refuted_citations": list(t1.ground_truth.forbidden_citations),
        },
        steps_taken=2,
        terminated_reason="completed",
        cost=CostSummary(),
    )
    sc = verify_answer(t1, run)
    assert sc.task_success is True
    assert sc.negative_transfer_rate == 0.0
    assert sc.citation_f1 == 1.0
