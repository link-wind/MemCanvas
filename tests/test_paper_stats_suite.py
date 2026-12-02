"""Offline tests for statistical reporting (bootstrap CI, exact sign test, LaTeX, SVG, suite)."""

from __future__ import annotations

from pathlib import Path

from experiments.run_paper_suite import run_paper_suite
from experiments.stats import (
    bootstrap_ci,
    paired_exact_sign_test,
    render_paper_latex,
    render_scaling_svg,
)


def test_bootstrap_ci_and_exact_paired_sign_test() -> None:
    ci = bootstrap_ci([1.0, 1.0, 1.0, 0.0, 1.0], n_resamples=2000, seed=7)
    assert abs(ci.mean - 0.8) < 1e-9
    assert 0.0 <= ci.ci_low <= ci.mean <= ci.ci_high <= 1.0
    assert ci.n == 5

    # 8 wins, 0 losses, 2 ties -> exact two-sided p = 2 * (1 / 2^8) = 2/256 = 0.0078125
    res = paired_exact_sign_test(
        [1, 1, 1, 1, 1, 1, 1, 1, 1, 0],
        [0, 0, 0, 0, 0, 0, 0, 0, 1, 0],
    )
    assert res.wins == 8
    assert res.losses == 0
    assert res.ties == 2
    assert abs(res.p_value - (2.0 / 256.0)) < 1e-12


def test_paper_suite_dryrun_exports_markdown_latex_and_svg(tmp_path: Path) -> None:
    out_dir = tmp_path / "suite_out"
    summary = run_paper_suite(
        mode="dryrun",
        models=["diagnostic-offline-policy"],
        seeds=[42, 101],
        backends=["memcanvas", "flat_graph", "filesystem"],
        bg_scales=[0, 6],
        include_rq2=True,
        rq2_capsules=6,
        include_rq3=True,
        working_budget=600,
        rq2_budget=750,
        max_steps=6,
        concurrency=2,
        out_dir=out_dir,
    )
    assert summary["n_records"] == 2 * (2 * 3 * 3 + 3 * 2)  # 2 seeds * (scaling + rq2)
    assert summary["n_rq3"] == 2
    assert (out_dir / "records.jsonl").exists()
    md = (out_dir / "paper_report.md").read_text(encoding="utf-8")
    tex = (out_dir / "paper_table.tex").read_text(encoding="utf-8")
    svg = (out_dir / "scaling_curves.svg").read_text(encoding="utf-8")

    assert "95% Bootstrap CI" in md
    assert "Paired Exact Significance Tests" in md
    assert r"\begin{table*}[t]" in tex
    assert r"\textbf{MemCanvas (Ours)}" in tex
    assert svg.startswith("<svg ")
    assert "</svg>" in svg

    # Verify standalone render helpers handle synthetic records cleanly.
    sample = [
        {
            "suite": "RQ1-Scaling",
            "scale_label": "bg=0 (~6p)",
            "avg_papers": 6.0,
            "model": "m1",
            "seed": 1,
            "backend": "memcanvas",
            "task_id": "t1",
            "task_success": True,
            "constraint_satisfaction": 1.0,
            "negative_transfer_rate": 0.0,
            "total_llm_tokens": 5000,
            "total_tool_calls": 4,
            "estimated_cost_usd": 0.001,
        }
    ]
    assert r"\toprule" in render_paper_latex(sample, backends=["memcanvas"])
    assert "<circle" in render_scaling_svg(sample, backends=["memcanvas"])
