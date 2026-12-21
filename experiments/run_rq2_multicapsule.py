"""RQ2 Multi-Capsule Selective Expansion runner (10 Capsules / ~130 Papers per task).

Specifically isolates the regime where MemCanvas (Contract + Lint + Expansion Hints +
Conflict-Aware Expansion) separates from ModularGraph (blind expansion without hints),
FlatGraph, and Filesystem under tight total token ceilings.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

from memcanvas_eval.runtime import AgentRunResult

from benchmarks.scicanvas import TaskScore, build_multi_capsule_tasks
from experiments.run_eval import ALL_BACKENDS, _load_gateway, format_summary_markdown
from experiments.run_scaling import _run_single


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run RQ2 10-Capsule Selective Expansion benchmark."
    )
    parser.add_argument("--mode", choices=["dryrun", "live"], default="live")
    parser.add_argument("--capsules", type=int, default=10)
    parser.add_argument("--backends", nargs="+", default=list(ALL_BACKENDS))
    parser.add_argument("--budget", type=int, default=750)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--seed", type=int, default=101)
    parser.add_argument("--provider", type=str, default="magpie")
    parser.add_argument("--model", type=str, default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument("--reasoning-effort", type=str, default="none")
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = (
        Path(args.out) if args.out else Path("experiments/runs") / f"rq2_cap{args.capsules}_{ts}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "llm_cache"
    gateway = _load_gateway(None, None, args.provider) if args.mode == "live" else None
    if gateway is not None:
        gateway.discover_models(args.provider)

    tasks = build_multi_capsule_tasks(total_capsules=args.capsules, seed=args.seed)
    jobs = [(bname, task) for bname in args.backends for task in tasks]

    scores: list[TaskScore] = []
    runs: list[AgentRunResult] = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.concurrency, len(jobs)))) as pool:
        futs = [
            pool.submit(
                _run_single,
                bg_scale=args.capsules,
                backend_name=bname,
                task=task,
                mode=args.mode,
                working_budget=args.budget,
                max_steps=args.max_steps,
                provider_name=args.provider,
                model=args.model,
                reasoning_effort=args.reasoning_effort,
                gateway=gateway,
                cache_dir=cache_dir,
            )
            for bname, task in jobs
        ]
        for fut in as_completed(futs):
            _, sc, rr = fut.result()
            scores.append(sc)
            runs.append(rr)

    # Order cleanly by backend then task_id.
    scores.sort(key=lambda s: (args.backends.index(s.backend_name), s.task_id))
    with (out_dir / "scores.jsonl").open("w", encoding="utf-8") as f:
        for sc in scores:
            f.write(sc.model_dump_json() + "\n")
    with (out_dir / "traces.jsonl").open("w", encoding="utf-8") as f:
        for rr in runs:
            f.write(rr.model_dump_json() + "\n")

    md = format_summary_markdown(
        scores,
        mode=args.mode,
        working_budget=args.budget,
        model_label=f"{args.model} ({args.capsules} capsules)",
    )
    (out_dir / "summary.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"Saved RQ2 multi-capsule results to: {out_dir}")


if __name__ == "__main__":
    main()
