"""Unified CLI evaluation runner for MemCanvas vs strong baselines on SciCanvas-Bench.

Examples:
    # Offline harness & mechanistic smoke test (zero API cost)
    uv run --group research python -m experiments.run_eval --mode dryrun

    # Verify Magpie DeepSeek connectivity & tool calling
    uv run --group research python -m experiments.run_eval \
        --ping-model workbuddy/deepseek-v4.1-flash

    # Live LLM evaluation via local Magpie gateway
    uv run --group research python -m experiments.run_eval \
        --mode live --provider magpie --model workbuddy/deepseek-v4.1-flash \
        --reasoning-effort none --budget 320
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from memcanvas_eval.backends import MemCanvasBackend, ModularGraphBackend
from memcanvas_eval.runtime import (
    AgentRunResult,
    AgentRuntime,
    LLMProvider,
    MemoryBackend,
    ModelPricing,
    ProviderConfig,
    ProviderGateway,
    TaskState,
)
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_eval.backends import FilesystemBackend, FlatGraphBackend

from benchmarks.scicanvas import (
    SciCompositionTask,
    TaskScore,
    get_seed_tasks,
    materialize_task,
    verify_answer,
)
from experiments.dryrun_agent import DiagnosticPolicyProvider

ALL_BACKENDS = ("memcanvas", "modular_graph", "flat_graph", "filesystem")


def _load_gateway(
    config_path: str | None, base_url: str | None, provider_name: str
) -> ProviderGateway:
    if config_path:
        gw = ProviderGateway.from_toml(config_path)
    elif Path("providers.local.toml").exists():
        gw = ProviderGateway.from_toml("providers.local.toml")
    else:
        gw = ProviderGateway()

    if base_url:
        existing = gw.providers.get(provider_name)
        if existing is not None:
            gw.providers[provider_name] = existing.model_copy(update={"base_url": base_url})
        else:
            gw.providers[provider_name] = ProviderConfig(name=provider_name, base_url=base_url)
    return gw


def _create_backend(name: str, work_dir: Path) -> tuple[MemoryBackend, list[Any]]:
    closables: list[Any] = []
    if name == "memcanvas":
        ws = MemCanvasWorkspace(work_dir / "memcanvas.db")
        closables.append(ws)
        return MemCanvasBackend(ws), closables
    if name == "modular_graph":
        ws = MemCanvasWorkspace(work_dir / "modular_graph.db")
        closables.append(ws)
        return ModularGraphBackend(ws), closables
    if name == "flat_graph":
        ws = MemCanvasWorkspace(work_dir / "flat_graph.db")
        closables.append(ws)
        return FlatGraphBackend(ws), closables
    if name == "filesystem":
        fs = FilesystemBackend(work_dir / "fs_workspace")
        closables.append(fs)
        return fs, closables
    raise ValueError(f"Unknown backend '{name}'. Choose from {ALL_BACKENDS}")


def run_benchmark(
    *,
    mode: str,
    backends: list[str],
    tasks: list[SciCompositionTask],
    working_budget: int = 800,
    max_steps: int = 8,
    provider_name: str = "magpie",
    model: str = "workbuddy/deepseek-v4.1-flash",
    reasoning_effort: str | None = None,
    base_url: str | None = None,
    providers_toml: str | None = None,
    output_dir: Path | None = None,
) -> tuple[list[TaskScore], list[AgentRunResult]]:
    scores: list[TaskScore] = []
    runs: list[AgentRunResult] = []
    cache_dir = (output_dir / "llm_cache") if output_dir is not None else None
    gateway = _load_gateway(providers_toml, base_url, provider_name) if mode == "live" else None

    resolved_model_label = model
    for backend_name in backends:
        for task in tasks:
            with tempfile.TemporaryDirectory(prefix=f"mc_{backend_name}_") as tmp:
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
                    elif mode == "live":
                        assert gateway is not None
                        provider, profile = gateway.resolve(
                            model,
                            provider_name=provider_name,
                            reasoning_effort=reasoning_effort,
                            cache_dir=cache_dir,
                        )
                        pricing = profile.pricing
                        resolved_model_label = profile.model_id
                    else:
                        raise ValueError(f"Unsupported mode: {mode}")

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
                    )
                    score = verify_answer(task, run_result)
                    runs.append(run_result)
                    scores.append(score)
                finally:
                    for obj in closables:
                        obj.close()

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        with (output_dir / "scores.jsonl").open("w", encoding="utf-8") as f:
            for sc in scores:
                f.write(sc.model_dump_json() + "\n")
        with (output_dir / "traces.jsonl").open("w", encoding="utf-8") as f:
            for rr in runs:
                f.write(rr.model_dump_json() + "\n")
        (output_dir / "summary.md").write_text(
            format_summary_markdown(
                scores,
                mode=mode,
                working_budget=working_budget,
                model_label=resolved_model_label if mode == "live" else "diagnostic-offline",
            ),
            encoding="utf-8",
        )

    return scores, runs


def format_summary_markdown(
    scores: list[TaskScore],
    *,
    mode: str,
    working_budget: int,
    model_label: str = "diagnostic-offline",
) -> str:
    by_backend: dict[str, list[TaskScore]] = defaultdict(list)
    for sc in scores:
        by_backend[sc.backend_name].append(sc)

    lines = [
        (
            f"# SciCanvas-Bench Evaluation Summary "
            f"(mode={mode}, model={model_label}, working_budget={working_budget})"
        ),
        "",
        (
            "| Backend | Success | Constraint | Conflict Det. | Cite F1 "
            "| Neg. Transfer ↓ | Missed Exp. ↓ | Avg Tokens | Avg Expands | Cost (USD) |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for bname, items in by_backend.items():
        n = max(1, len(items))
        succ = sum(1 for x in items if x.task_success) / n
        cons = sum(x.constraint_satisfaction for x in items) / n
        conf = sum(x.conflict_detection_rate for x in items) / n
        f1 = sum(x.citation_f1 for x in items) / n
        neg = sum(x.negative_transfer_rate for x in items) / n
        miss = sum(x.missed_expansion_rate for x in items) / n
        toks = sum(x.total_llm_tokens for x in items) / n
        exps = sum(x.expand_calls for x in items) / n
        usd = sum(x.estimated_cost_usd for x in items)
        lines.append(
            f"| `{bname}` | {succ:.0%} | {cons:.2f} | {conf:.2f} | {f1:.2f} "
            f"| {neg:.2f} | {miss:.2f} | {toks:.0f} | {exps:.1f} | ${usd:.5f} |"
        )

    lines.extend(["", "## Per-Task Breakdown", ""])
    lines.append(
        "| Task | Backend | Success | Constraint | Conflicts | Cite F1 "
        "| Neg. Trans | Missed Exp | Tokens |"
    )
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for sc in scores:
        mark = "PASS" if sc.task_success else "FAIL"
        lines.append(
            f"| `{sc.task_id}` | `{sc.backend_name}` | {mark} | {sc.constraint_satisfaction:.2f} "
            f"| {sc.conflict_detection_rate:.2f} | {sc.citation_f1:.2f} "
            f"| {sc.negative_transfer_rate:.2f} | {sc.missed_expansion_rate:.2f} "
            f"| {sc.total_llm_tokens} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SciCanvas-Bench across memory backends.")
    parser.add_argument("--mode", choices=["dryrun", "live"], default="dryrun")
    parser.add_argument("--backends", nargs="+", default=list(ALL_BACKENDS))
    parser.add_argument("--budget", type=int, default=800)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--provider", type=str, default="magpie")
    parser.add_argument("--model", type=str, default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument("--reasoning-effort", type=str, default=None)
    parser.add_argument("--base-url", type=str, default=None)
    parser.add_argument("--providers-toml", type=str, default=None)
    parser.add_argument("--ping-model", type=str, default=None)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    if args.ping_model:
        gw = _load_gateway(args.providers_toml, args.base_url, args.provider)
        res = gw.ping(
            args.ping_model,
            provider_name=args.provider,
            reasoning_effort=args.reasoning_effort,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else Path("experiments/runs") / f"{args.mode}_{ts}"
    tasks = get_seed_tasks()

    scores, _ = run_benchmark(
        mode=args.mode,
        backends=args.backends,
        tasks=tasks,
        working_budget=args.budget,
        max_steps=args.max_steps,
        provider_name=args.provider,
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        base_url=args.base_url,
        providers_toml=args.providers_toml,
        output_dir=out_dir,
    )
    print(
        format_summary_markdown(
            scores,
            mode=args.mode,
            working_budget=args.budget,
            model_label=args.model if args.mode == "live" else "diagnostic-offline",
        )
    )
    print(f"Saved logs and summary to: {out_dir}")


if __name__ == "__main__":
    main()
