"""Run only the audited Checkpoint 3 slices against a shared $1.20 ledger."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from experiments.probe_budget import ProbeBudget
from experiments.run_autonomous import PILOT_MODELS, write_json
from experiments.run_real_scicanvas import DEFAULT_WORKSPACE, MAGPIE_URL, MAX_CHECKPOINT3_USD

HARD_TASKS = (
    "tidal_threshold", "freight_reversal", "route_compatibility",
    "censored_materials", "observatory_versions", "drainage_join",
)


def _preflight() -> set[str]:
    request = urllib.request.Request(
        f"{MAGPIE_URL}/models", headers={"Authorization": "Bearer magpie"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=5) as stream:
        models = json.load(stream)["data"]
    return {row["id"] for row in models}


def _run_child(module: str, args: list[str], log: Path, env: dict[str, str]) -> int:
    print(f"{module} → {log}", flush=True)
    with log.open("w", encoding="utf-8") as stream:
        return subprocess.run(
            [sys.executable, "-m", module, *args],
            stdout=stream, stderr=subprocess.STDOUT, env=env, check=False,
        ).returncode


def _write_report(output: Path, budget: ProbeBudget, statuses: dict[str, str]) -> None:
    rows = budget.totals()
    total = sum(float(row["usd"]) for row in rows)
    write_json(output / "spend.json", {
        "budget_db": str(budget.path),
        "hard_cap_usd": budget.limit_usd,
        "ledger_total_usd": round(total, 8),
        "metered_usd": round(sum(float(r["usd"]) for r in rows if r["status"] == "metered"), 8),
        "reserved_usd": round(sum(float(r["usd"]) for r in rows if r["status"] == "reserved"), 8),
        "non_cached_calls": sum(int(r["calls"]) for r in rows if r["status"] != "cached"),
        "overrun_calls": sum(int(r["calls"]) for r in rows if r["status"] == "overrun"),
        "requests": rows,
    })
    write_json(output / "pilot_status.json", statuses)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, default=Path("experiments/runs/checkpoint3_pilot")
    )
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--real-context-cap", type=int, default=1_000_000)
    args = parser.parse_args()
    if args.real_context_cap < 1:
        parser.error("--real-context-cap must be positive.")
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    budget = ProbeBudget(output / "api_budget.db", MAX_CHECKPOINT3_USD, max_calls=20_000)
    provider_config = output / "magpie.toml"
    provider_config.write_text(
        '[providers.magpie]\nbase_url = "http://127.0.0.1:3425/v1"\n'
        'api_key_env = "MAGPIE_API_KEY"\n', encoding="utf-8",
    )
    env = {**os.environ, "MAGPIE_API_KEY": "magpie", "NO_PROXY": "127.0.0.1,localhost"}
    deepseek, glm = PILOT_MODELS
    bounds = ["--budget-db", str(budget.path), "--budget-usd", str(budget.limit_usd)]
    provider = ["--providers-toml", str(provider_config)]
    suites = {
        "a_scicanvas_hard": ("experiments.run_hard_and_ablations", [
            "--mode", "live", "--graph-mode", "extractive", "--models", deepseek, glm,
            "--papers-per-task", "60", "--task-ids", *HARD_TASKS, "--working-budget", "800",
            "--max-steps", "6", "--backends", "memcanvas", "without_hint_suppression",
            "without_linter", "flat_graph", "--budget-max-calls", str(budget.max_calls), *provider,
        ]),
        "b_high_compression": ("experiments.run_autonomous", [
            "--task", "high-compression", "--working-budget", "640",
            "--max-calls", str(budget.max_calls), *provider,
        ]),
        "c_longmemeval_windows": ("experiments.run_longmemeval", [
            "--mode", "live", "--split", "s", "--limit", "10", "--seed", "42",
            "--models", deepseek, "--judge-model", glm, "--granularity", "turn_window",
            "--memcanvas-index-mode", "structured", "--no-download",
            "--backends", "memcanvas", "flat_graph", *provider,
        ]),
        "d_real_scicanvas": ("experiments.run_real_scicanvas", [
            "run", "--workspace", str(args.workspace), "--limit", "5", "--models", deepseek,
            "--index-mode", "autonomous", "--max-context-tokens", str(args.real_context_cap),
            "--backends", "dense_rag", "filesystem", "memcanvas", "without_linter",
            "flat_graph", "long_context",
        ]),
    }
    statuses = dict.fromkeys(suites, "pending")
    try:
        ingest = _run_child("experiments.run_real_scicanvas", [
            "ingest", "--workspace", str(args.workspace), "--timeout", "10",
            "--from-pdfs", "workspaces/related_work_arxiv/corpus",
            "--report", str(output / "corpus_audit.json"),
        ], output / "ingestion.log", env)
        if ingest:
            statuses["d_real_scicanvas"] = "blocked: incomplete verified PDF corpus or task rubric"
        try:
            missing = set(PILOT_MODELS) - _preflight()
            if missing:
                raise ValueError(f"Models missing from Magpie: {sorted(missing)}.")
        except (OSError, ValueError, KeyError) as exc:
            statuses["magpie_preflight"] = f"{type(exc).__name__}: {exc}"
            for name, status in statuses.copy().items():
                if status == "pending":
                    statuses[name] = "blocked: Magpie preflight"
            print(statuses["magpie_preflight"], file=sys.stderr)
            return 1
        statuses["magpie_preflight"] = "passed"
        for name, (module, command) in suites.items():
            if statuses[name] != "pending":
                continue
            rc = _run_child(module, [
                *command, *bounds, "--output-dir", str(output / name), "--local-embeddings",
            ], output / f"{name}.log", env)
            statuses[name] = "completed" if rc == 0 else f"incomplete: exit {rc}"
        return int(any(statuses[name] != "completed" for name in suites))
    finally:
        _write_report(output, budget, statuses)


if __name__ == "__main__":
    raise SystemExit(main())
