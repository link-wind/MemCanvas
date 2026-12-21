"""Concurrent multi-scale Scaling Experiment runner for SciCanvas-Bench.

Evaluates MemCanvas vs ModularGraph vs FlatGraph vs Filesystem across increasing
corpus sizes (`--bg-scales 0 10 25` -> ~10 / ~40 / ~95 papers per task) to map the
quality-vs-cost crossover regime.
"""

from __future__ import annotations

import argparse
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

from memcanvas_eval.runtime import (
    AgentRunResult,
    AgentRuntime,
    LLMProvider,
    ModelPricing,
    ProviderGateway,
    TaskState,
)
from memcanvas_eval.backends import FlatGraphBackend

from benchmarks.scicanvas import (
    SciCompositionTask,
    TaskScore,
    build_scaled_tasks,
    materialize_task,
    verify_answer,
)
from experiments.dryrun_agent import DiagnosticPolicyProvider
from experiments.run_eval import ALL_BACKENDS, _create_backend, _load_gateway


def _run_single(
    *,
    bg_scale: int,
    backend_name: str,
    task: SciCompositionTask,
    mode: str,
    working_budget: int,
    max_steps: int,
    provider_name: str,
    model: str,
    reasoning_effort: str | None,
    gateway: ProviderGateway | None,
    cache_dir: Path | None,
    max_total_tokens: int = 30000,
) -> tuple[int, TaskScore, AgentRunResult]:
    with tempfile.TemporaryDirectory(prefix=f"mc_{backend_name}_bg{bg_scale}_") as tmp:
        backend, closables = _create_backend(backend_name, Path(tmp))
        try:
            materialize_task(task, backend, agent_id="researcher")

            provider: LLMProvider
            pricing = ModelPricing()
            if mode == "dryrun":
                provider = DiagnosticPolicyProvider(
                    target_canvas_id=task.target_canvas_id,
                    query=task.composition_query,
                )
            else:
                assert gateway is not None
                provider, profile = gateway.resolve(
                    model,
                    provider_name=provider_name,
                    reasoning_effort=reasoning_effort,
                    cache_dir=cache_dir,
                )
                pricing = profile.pricing

            runtime = AgentRuntime(
                backend,
                provider,
                input_cost_per_1m=pricing.input_per_1m,
                output_cost_per_1m=pricing.output_per_1m,
                cache_read_cost_per_1m=pricing.cache_read_per_1m,
            )
            canvas_id = (
                backend.global_canvas_id
                if isinstance(backend, FlatGraphBackend)
                else task.target_canvas_id
            )
            state = TaskState(
                task_id=task.task_id,
                canvas_id=canvas_id,
                query=task.composition_query,
            )
            run_result = runtime.run_task(
                agent_id="researcher",
                task_state=state,
                task_prompt=task.task_prompt,
                working_budget=working_budget,
                max_steps=max_steps,
                max_total_tokens=max_total_tokens,
            )
            score = verify_answer(task, run_result)
            return bg_scale, score, run_result
        finally:
            for obj in closables:
                obj.close()


def format_scaling_report(
    results: list[tuple[int, int, TaskScore]],
    *,
    mode: str,
    model_label: str,
    working_budget: int,
    backends: list[str],
) -> str:
    by_scale_backend: dict[tuple[int, str], list[TaskScore]] = defaultdict(list)
    avg_papers_by_scale: dict[int, list[int]] = defaultdict(list)
    for bg_scale, n_papers, score in results:
        by_scale_backend[(bg_scale, score.backend_name)].append(score)
        avg_papers_by_scale[bg_scale].append(n_papers)

    scales = sorted(avg_papers_by_scale.keys())
    lines = [
        (
            f"# SciCanvas-Bench Scaling Report "
            f"(mode={mode}, model={model_label}, working_budget={working_budget})"
        ),
        "",
        (
            "| Scale (bg/topic · avg papers) | Backend | Success | Constraint | Conflicts "
            "| Cite F1 | Neg. Trans ↓ | Missed Exp ↓ | Avg Tokens | Avg Tools | Cost (USD) |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sc_bg in scales:
        avg_p = sum(avg_papers_by_scale[sc_bg]) / max(1, len(avg_papers_by_scale[sc_bg]))
        label = f"bg={sc_bg} (~{avg_p:.0f} papers)"
        for bname in backends:
            items = by_scale_backend.get((sc_bg, bname), [])
            if not items:
                continue
            n = len(items)
            succ = sum(1 for x in items if x.task_success) / n
            cons = sum(x.constraint_satisfaction for x in items) / n
            conf = sum(x.conflict_detection_rate for x in items) / n
            f1 = sum(x.citation_f1 for x in items) / n
            neg = sum(x.negative_transfer_rate for x in items) / n
            miss = sum(x.missed_expansion_rate for x in items) / n
            toks = sum(x.total_llm_tokens for x in items) / n
            tcalls = sum(x.total_tool_calls for x in items) / n
            usd = sum(x.estimated_cost_usd for x in items)
            lines.append(
                f"| {label} | `{bname}` | {succ:.0%} | {cons:.2f} | {conf:.2f} "
                f"| {f1:.2f} | {neg:.2f} | {miss:.2f} | {toks:.0f} | {tcalls:.1f} | ${usd:.5f} |"
            )

    lines.extend(["", "## Per-Task Details", ""])
    lines.append(
        "| Scale | Task | Backend | Success | Constraint | Conflicts "
        "| Cite F1 | Neg. Trans | Missed Exp | Tokens | Tools |"
    )
    lines.append("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    ordered = sorted(results, key=lambda r: (r[0], r[2].task_id, backends.index(r[2].backend_name)))
    for bg_scale, _, sc in ordered:
        mark = "PASS" if sc.task_success else "FAIL"
        lines.append(
            f"| bg={bg_scale} | `{sc.task_id}` | `{sc.backend_name}` | {mark} "
            f"| {sc.constraint_satisfaction:.2f} | {sc.conflict_detection_rate:.2f} "
            f"| {sc.citation_f1:.2f} | {sc.negative_transfer_rate:.2f} "
            f"| {sc.missed_expansion_rate:.2f} | {sc.total_llm_tokens} | {sc.total_tool_calls} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run multi-scale SciCanvas-Bench scaling sweep.")
    parser.add_argument("--mode", choices=["dryrun", "live"], default="live")
    parser.add_argument("--bg-scales", nargs="+", type=int, default=[0, 12, 28])
    parser.add_argument("--backends", nargs="+", default=list(ALL_BACKENDS))
    parser.add_argument("--budget", type=int, default=350)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--provider", type=str, default="magpie")
    parser.add_argument("--model", type=str, default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument("--reasoning-effort", type=str, default="none")
    parser.add_argument("--base-url", type=str, default=None)
    parser.add_argument("--providers-toml", type=str, default=None)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else Path("experiments/runs") / f"scaling_{args.mode}_{ts}"
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "llm_cache"
    gateway = (
        _load_gateway(args.providers_toml, args.base_url, args.provider)
        if args.mode == "live"
        else None
    )
    if gateway is not None:
        # Warm discovery cache once before spawning worker threads.
        gateway.discover_models(args.provider)

    jobs: list[tuple[int, int, str, SciCompositionTask]] = []
    for bg in args.bg_scales:
        tasks = build_scaled_tasks(n_background_per_topic=bg, seed=args.seed, opaque_ids=True)
        for task in tasks:
            n_papers = sum(len(t.nodes) for t in task.topics)
            for bname in args.backends:
                jobs.append((bg, n_papers, bname, task))

    scored_results: list[tuple[int, int, TaskScore]] = []
    all_runs: list[AgentRunResult] = []
    workers = max(1, min(args.concurrency, len(jobs)))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(
                _run_single,
                bg_scale=bg,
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
            ): (bg, n_papers)
            for bg, n_papers, bname, task in jobs
        }
        for fut in as_completed(future_map):
            bg, n_papers = future_map[fut]
            _, score, run_res = fut.result()
            scored_results.append((bg, n_papers, score))
            all_runs.append(run_res)

    with (out_dir / "scores.jsonl").open("w", encoding="utf-8") as f:
        for _, _, sc in scored_results:
            f.write(sc.model_dump_json() + "\n")
    with (out_dir / "traces.jsonl").open("w", encoding="utf-8") as f:
        for rr in all_runs:
            f.write(rr.model_dump_json() + "\n")

    report = format_scaling_report(
        scored_results,
        mode=args.mode,
        model_label=args.model if args.mode == "live" else "diagnostic-offline",
        working_budget=args.budget,
        backends=args.backends,
    )
    (out_dir / "scaling_report.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved scaling artifacts to: {out_dir}")


if __name__ == "__main__":
    main()
