"""Multi-model × multi-seed statistical evaluation suite for ACL / IJCAI / ICML paper tables.

Runs Scaling (RQ1) + 10-Capsule Selective Expansion (RQ2) + Multi-Agent Refutation (RQ3)
across multiple model families and random seeds, exporting:
  - `records.jsonl`: raw per-run structured metrics (resume-friendly via per-model LLM cache)
  - `paper_report.md`: pooled & per-model tables with 95% Bootstrap CIs + exact paired p-values
  - `paper_table.tex`: camera-ready booktabs LaTeX table
  - `scaling_curves.svg`: vector figure plotting Task Success & Token Cost vs. Corpus Size

Examples:
    # Instant zero-cost offline verification
    uv run --group research python -m experiments.run_paper_suite --mode dryrun --seeds 42 101 202

    # Multi-model live Magpie paper run (3 seeds × 2-3 model families)
    uv run --group research python -m experiments.run_paper_suite --mode live --provider magpie \
        --models workbuddy/deepseek-v4.1-flash codex/gpt-6-luna corecode/claude-haiku-5-5 \
        --seeds 42 101 202 --bg-scales 0 12 28 --include-rq2 --include-rq3 --concurrency 6
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmarks.scicanvas import (
    SciCompositionTask,
    build_multi_capsule_tasks,
    build_scaled_tasks,
)
from experiments.run_eval import ALL_BACKENDS, _load_gateway
from experiments.run_rq3_collab import run_rq3_experiment
from experiments.run_scaling import _run_single
from experiments.stats import (
    render_paper_latex,
    render_paper_markdown,
    render_scaling_svg,
)


def _model_slug(model: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in model)


def _effective_reasoning_effort(model: str, requested: str | None) -> str | None:
    if requested is None or requested.lower() in ("", "omit", "null"):
        return None
    if requested.lower() == "auto":
        return "none" if "deepseek" in model.lower() else None
    return requested


def run_paper_suite(
    *,
    mode: str,
    models: list[str],
    seeds: list[int],
    backends: list[str],
    bg_scales: list[int],
    include_rq2: bool = True,
    rq2_capsules: int = 10,
    include_rq3: bool = True,
    working_budget: int = 350,
    rq2_budget: int = 750,
    rq3_budget: int = 500,
    max_steps: int = 8,
    max_total_tokens: int = 65000,
    concurrency: int = 4,
    provider_name: str = "magpie",
    reasoning_effort: str | None = "auto",
    out_dir: Path,
) -> dict[str, Any]:
    """Execute the full multi-model × multi-seed evaluation suite and write paper artifacts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    gateway = _load_gateway(None, None, provider_name) if mode == "live" else None
    if gateway is not None:
        discovered = gateway.discover_models(provider_name)
        if provider_name == "magpie" and not discovered:
            raise RuntimeError(
                "Local Magpie gateway unreachable (0 models discovered). "
                "Ensure Magpie is running and network access is allowed."
            )

    effective_models = models if mode == "live" else ["diagnostic-offline-policy"]

    # Build per-model job buckets and interleave round-robin to spread load across upstreams.
    jobs_by_model: list[list[dict[str, Any]]] = []
    for model in effective_models:
        model_jobs: list[dict[str, Any]] = []
        model_cache = out_dir / "llm_cache" / _model_slug(model)
        for seed in seeds:
            for bg in bg_scales:
                tasks = build_scaled_tasks(n_background_per_topic=bg, seed=seed, opaque_ids=True)
                avg_papers = sum(sum(len(t.nodes) for t in tk.topics) for tk in tasks) / max(
                    1, len(tasks)
                )
                scale_label = f"bg={bg} (~{avg_papers:.0f}p)"
                for bname in backends:
                    for tk in tasks:
                        model_jobs.append(
                            {
                                "suite": "RQ1-Scaling",
                                "scale_label": scale_label,
                                "bg_scale": bg,
                                "avg_papers": round(avg_papers, 1),
                                "model": model,
                                "seed": seed,
                                "backend": bname,
                                "task": tk,
                                "budget": working_budget,
                                "cache_dir": model_cache,
                            }
                        )

            if include_rq2:
                rq2_tasks = build_multi_capsule_tasks(total_capsules=rq2_capsules, seed=seed)
                avg_p2 = sum(sum(len(t.nodes) for t in tk.topics) for tk in rq2_tasks) / max(
                    1, len(rq2_tasks)
                )
                scale_label2 = f"{rq2_capsules}cap (~{avg_p2:.0f}p)"
                for bname in backends:
                    for tk in rq2_tasks:
                        model_jobs.append(
                            {
                                "suite": "RQ2-MultiCap",
                                "scale_label": scale_label2,
                                "bg_scale": rq2_capsules,
                                "avg_papers": round(avg_p2, 1),
                                "model": model,
                                "seed": seed,
                                "backend": bname,
                                "task": tk,
                                "budget": rq2_budget,
                                "cache_dir": model_cache,
                            }
                        )
        jobs_by_model.append(model_jobs)

    jobs: list[dict[str, Any]] = []
    max_bucket = max((len(b) for b in jobs_by_model), default=0)
    for idx in range(max_bucket):
        for bucket in jobs_by_model:
            if idx < len(bucket):
                jobs.append(bucket[idx])

    print(
        f"[paper_suite] mode={mode} models={effective_models} seeds={seeds} "
        f"total_jobs={len(jobs)} concurrency={concurrency} max_total_tokens={max_total_tokens}",
        flush=True,
    )

    records: list[dict[str, Any]] = []

    def _exec(job: dict[str, Any]) -> dict[str, Any]:
        tk: SciCompositionTask = job["task"]
        try:
            _, score, run_res = _run_single(
                bg_scale=job["bg_scale"],
                backend_name=job["backend"],
                task=tk,
                mode=mode,
                working_budget=job["budget"],
                max_steps=max_steps,
                max_total_tokens=max_total_tokens,
                provider_name=provider_name,
                model=job["model"],
                reasoning_effort=_effective_reasoning_effort(job["model"], reasoning_effort),
                gateway=gateway,
                cache_dir=job["cache_dir"] if mode == "live" else None,
            )
            return {
                "suite": job["suite"],
                "scale_label": job["scale_label"],
                "avg_papers": job["avg_papers"],
                "model": job["model"],
                "seed": job["seed"],
                "backend": score.backend_name,
                "task_id": score.task_id,
                "task_success": score.task_success,
                "constraint_satisfaction": score.constraint_satisfaction,
                "conflict_detection_rate": score.conflict_detection_rate,
                "citation_f1": score.citation_f1,
                "negative_transfer_rate": score.negative_transfer_rate,
                "missed_expansion_rate": score.missed_expansion_rate,
                "total_llm_tokens": score.total_llm_tokens,
                "total_tool_calls": score.total_tool_calls,
                "expand_calls": run_res.cost.expand_calls,
                "estimated_cost_usd": score.estimated_cost_usd,
                "terminated_reason": run_res.terminated_reason,
                "steps_taken": run_res.steps_taken,
                "error": None,
            }
        except Exception as exc:
            return {
                "suite": job["suite"],
                "scale_label": job["scale_label"],
                "avg_papers": job["avg_papers"],
                "model": job["model"],
                "seed": job["seed"],
                "backend": job["backend"],
                "task_id": tk.task_id,
                "task_success": False,
                "constraint_satisfaction": 0.0,
                "conflict_detection_rate": 0.0,
                "citation_f1": 0.0,
                "negative_transfer_rate": 0.0,
                "missed_expansion_rate": 1.0,
                "total_llm_tokens": 0,
                "total_tool_calls": 0,
                "expand_calls": 0,
                "estimated_cost_usd": 0.0,
                "terminated_reason": "error",
                "steps_taken": 0,
                "error": str(exc)[:240],
            }

    records_path = out_dir / "records.jsonl"
    done_count = 0
    with (
        ThreadPoolExecutor(max_workers=max(1, min(concurrency, len(jobs)))) as pool,
        records_path.open("w", encoding="utf-8") as rec_f,
    ):
        futs = [pool.submit(_exec, job) for job in jobs]
        for fut in as_completed(futs):
            rec = fut.result()
            records.append(rec)
            rec_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            rec_f.flush()
            done_count += 1
            if done_count % max(1, min(6, len(jobs))) == 0 or done_count == len(jobs):
                mark = "ERR" if rec.get("error") else ("PASS" if rec["task_success"] else "FAIL")
                print(
                    f"  [{done_count}/{len(jobs)}] {rec['model']} s={rec['seed']} "
                    f"{rec['scale_label']} {rec['backend']} {rec['task_id']} -> {mark} "
                    f"({rec['total_llm_tokens']} tok, ${rec['estimated_cost_usd']:.5f})",
                    flush=True,
                )

    rq3_rows: list[dict[str, Any]] = []
    if include_rq3:
        for model in effective_models:
            rq3_res = run_rq3_experiment(
                mode=mode,
                provider_name=provider_name,
                model=model,
                reasoning_effort=_effective_reasoning_effort(model, reasoning_effort),
                working_budget=rq3_budget,
                cache_dir=(out_dir / "llm_cache" / _model_slug(model)) if mode == "live" else None,
            )
            for r in rq3_res:
                row = r.model_dump()
                row["model"] = model
                rq3_rows.append(row)
        (out_dir / "rq3_results.json").write_text(
            json.dumps(rq3_rows, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # Sort records deterministically before rendering tables and charts.
    records.sort(
        key=lambda r: (
            r["suite"],
            float(r["avg_papers"]),
            r["model"],
            int(r["seed"]),
            r["task_id"],
            backends.index(r["backend"]) if r["backend"] in backends else 99,
        )
    )

    md_text = render_paper_markdown(
        records,
        backends=backends,
        models=effective_models,
        seeds=seeds,
        rq3_rows=rq3_rows if rq3_rows else None,
    )
    tex_text = render_paper_latex(records, backends=backends)
    svg_text = render_scaling_svg(records, backends=backends)

    (out_dir / "paper_report.md").write_text(md_text, encoding="utf-8")
    (out_dir / "paper_table.tex").write_text(tex_text, encoding="utf-8")
    (out_dir / "scaling_curves.svg").write_text(svg_text, encoding="utf-8")

    total_usd = sum(float(r["estimated_cost_usd"]) for r in records) + sum(
        float(r["estimated_cost_usd"]) for r in rq3_rows
    )
    print(f"\n[paper_suite] Complete! Total cost: ${total_usd:.5f} -> {out_dir}")
    return {
        "out_dir": str(out_dir),
        "n_records": len(records),
        "n_rq3": len(rq3_rows),
        "total_cost_usd": total_usd,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-model × multi-seed MemCanvas paper suite.")
    parser.add_argument("--mode", choices=["dryrun", "live"], default="dryrun")
    parser.add_argument("--provider", default="magpie")
    parser.add_argument(
        "--models",
        nargs="+",
        default=["workbuddy/deepseek-v4.1-flash"],
        help="One or more model IDs on the provider gateway.",
    )
    parser.add_argument("--seeds", type=int, nargs="+", default=[42, 101, 202])
    parser.add_argument("--bg-scales", type=int, nargs="+", default=[0, 12, 28])
    parser.add_argument("--backends", nargs="+", default=list(ALL_BACKENDS))
    parser.add_argument("--include-rq2", action="store_true", default=False)
    parser.add_argument("--rq2-capsules", type=int, default=10)
    parser.add_argument("--include-rq3", action="store_true", default=False)
    parser.add_argument("--budget", type=int, default=350)
    parser.add_argument("--rq2-budget", type=int, default=750)
    parser.add_argument("--rq3-budget", type=int, default=500)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--max-total-tokens", type=int, default=65000)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--reasoning-effort", default="auto")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else Path("experiments/runs") / f"paper_suite_{ts}"
    run_paper_suite(
        mode=args.mode,
        models=args.models,
        seeds=args.seeds,
        backends=args.backends,
        bg_scales=args.bg_scales,
        include_rq2=args.include_rq2,
        rq2_capsules=args.rq2_capsules,
        include_rq3=args.include_rq3,
        working_budget=args.budget,
        rq2_budget=args.rq2_budget,
        rq3_budget=args.rq3_budget,
        max_steps=args.max_steps,
        max_total_tokens=args.max_total_tokens,
        concurrency=args.concurrency,
        provider_name=args.provider,
        reasoning_effort=args.reasoning_effort,
        out_dir=out_dir,
    )


if __name__ == "__main__":
    main()
