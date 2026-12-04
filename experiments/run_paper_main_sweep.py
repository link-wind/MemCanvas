"""Plan or resume the five main-track paper suites using one Magpie budget."""

from __future__ import annotations

import argparse
import fcntl
import json
import shlex
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from experiments.probe_budget import MAX_SWEEP_USD, ProbeBudget
from experiments.run_autonomous import PILOT_BACKENDS, write_json
from experiments.run_eval import _load_gateway
from experiments.run_longmemeval import _judges
from experiments.run_real_scicanvas import DEFAULT_WORKSPACE, magpie_gateway

ROOT = Path(__file__).resolve().parents[1]
EMBEDDING_CACHE = Path(".cache/fastembed")
PRIMARY_MODELS = (
    "workbuddy/deepseek-v4.1-flash", "workbuddy/glm-5.3-flash", "codex/gpt-6-luna",
)
FLAGSHIP_MODEL = "workbuddy/deepseek-v4-pro"
ALL_MODELS = (*PRIMARY_MODELS, FLAGSHIP_MODEL)
MAX_CALLS = 100_000
COMMON_BACKENDS = ("memcanvas", "dense_rag", "flat_graph", "filesystem", "long_context")
FLAGSHIP_BACKENDS = (
    "memcanvas", "without_linter", "without_typed_edges", "without_hint_suppression",
    "long_context", "dense_rag", "raptor", "flat_graph", "filesystem",
)
LONGMEM_ARGS = (
    "--mode", "live", "--split", "s", "--question-types", "knowledge-update", "multi-session",
    "--seed", "42", "--granularity", "turn_window", "--memcanvas-index-mode", "structured",
)


@dataclass(frozen=True)
class RunSpec:
    suite: str
    name: str
    runner: str
    models: tuple[str, ...]
    args: tuple[str, ...]


RUNS = (
    RunSpec("autonomous", "s1a_four_hop", "run_autonomous", ALL_MODELS,
            ("--task", "four-hop", "--backends", *PILOT_BACKENDS)),
    RunSpec("autonomous", "s1b_high_compression", "run_autonomous", ALL_MODELS,
            ("--task", "high-compression", "--backends", *PILOT_BACKENDS)),
    RunSpec("scicanvas_hard", "s2a_primary", "run_hard_and_ablations", PRIMARY_MODELS,
            ("--mode", "live", "--task-limit", "12", "--papers-per-task", "72",
             "--working-budget", "800", "--amem-max-notes", "100", "--preset", "full")),
    RunSpec("scicanvas_hard", "s2b_flagship", "run_hard_and_ablations", (FLAGSHIP_MODEL,),
            ("--mode", "live", "--task-limit", "12", "--papers-per-task", "72",
             "--working-budget", "800", "--backends", *FLAGSHIP_BACKENDS)),
    RunSpec("rq3", "s3_rq3_topologies", "run_rq3_topologies", ALL_MODELS, ("--mode", "live")),
    RunSpec("longmemeval", "s4a_longmemeval", "run_longmemeval", PRIMARY_MODELS,
            (*LONGMEM_ARGS, "--limit", "40", "--backends", *COMMON_BACKENDS)),
    RunSpec("longmemeval", "s4b_longmemeval_raptor", "run_longmemeval", (PRIMARY_MODELS[0],),
            (*LONGMEM_ARGS, "--limit", "10", "--backends", "raptor")),
    RunSpec("real_scicanvas", "s5_real_scicanvas", "run_real_scicanvas", ALL_MODELS,
            ("run", "--workspace", str(DEFAULT_WORKSPACE), "--limit", "18",
             "--index-mode", "structured", "--max-context-tokens", "1000000",
             "--backends", *COMMON_BACKENDS)),
)
SUITES = tuple(dict.fromkeys(run.suite for run in RUNS))


def _command(spec: RunSpec, output: Path, budget_usd: float) -> list[str]:
    cmd = [
        sys.executable, "-m", f"experiments.{spec.runner}", *spec.args,
        "--models", *spec.models, "--output-dir", str(output / spec.name),
        "--budget-db", str(output / "api_budget.db"), "--budget-usd", str(budget_usd),
        "--allow-sweep-budget",
    ]
    if spec.suite != "rq3":
        cmd.extend(("--embedding-cache", str(EMBEDDING_CACHE), "--local-embeddings"))
    if spec.suite == "autonomous":
        cmd.extend(("--max-calls", str(MAX_CALLS)))
    elif spec.suite in {"scicanvas_hard", "rq3"}:
        cmd.extend(("--budget-max-calls", str(MAX_CALLS)))
    return cmd


def _preflight(runs: list[RunSpec]) -> None:
    standard_models = {
        model for run in runs if run.suite != "real_scicanvas" for model in run.models
    }
    for run in runs:
        if run.suite == "longmemeval":
            standard_models.update(_judges(run.models, None).values())
    real_models = {model for run in runs if run.suite == "real_scicanvas" for model in run.models}
    if standard_models:
        discovered = _load_gateway(None, None, "magpie").discover_models("magpie")
        if missing := standard_models - discovered.keys():
            raise ValueError(f"Magpie did not advertise the requested models: {sorted(missing)}.")
    if real_models:
        discovered = magpie_gateway().discover_models("magpie")
        if missing := real_models - discovered.keys():
            raise ValueError(f"RealSciCanvas Magpie did not advertise: {sorted(missing)}.")


def _write_status(output: Path, state: dict[str, Any]) -> None:
    state["suites"] = {}
    for suite in SUITES:
        members = [
            state["runs"].get(run.name, {}).get("status", "pending")
            for run in RUNS if run.suite == suite
        ]
        if all(status == "complete" for status in members):
            status = "complete"
        else:
            status = next(
                (status for status in ("running", "failed", "interrupted", "complete")
                 if status in members), "pending",
            )
            if status == "complete":
                status = "partial"
        state["suites"][suite] = status
    write_json(output / "sweep_status.json", state)


def _live(output: Path, runs: list[RunSpec], budget_usd: float, lock_fd: int) -> int:
    path = output / "sweep_status.json"
    state = json.loads(path.read_bytes()) if path.exists() else {"runs": {}}
    state.update(budget_usd=budget_usd, budget_db=str(output / "api_budget.db"), error=None)
    for record in state["runs"].values():
        if record["status"] == "running":
            record["status"] = "interrupted"
    budget = ProbeBudget(
        output / "api_budget.db", budget_usd, max_calls=MAX_CALLS, max_limit_usd=MAX_SWEEP_USD,
    )
    current = None
    try:
        for spec in runs:
            record = state["runs"].get(spec.name)
            # The command at a fixed budget fingerprints experimental settings, including paths.
            if record and record["configuration"] != _command(spec, output, MAX_SWEEP_USD)[1:]:
                raise ValueError(f"Settings changed for {spec.name}. Use a fresh output directory.")
        _write_status(output, state)
        _preflight(runs)
        for spec in runs:
            previous = state["runs"].get(spec.name, {})
            if previous.get("status") == "complete":
                continue
            command = _command(spec, output, budget_usd)
            current = {
                "status": "running",
                "attempts": previous.get("attempts", 0) + 1,
                "configuration": _command(spec, output, MAX_SWEEP_USD)[1:],
                "command": command,
            }
            state["runs"][spec.name] = current
            _write_status(output, state)
            print(shlex.join(command), flush=True)
            # Keep the lock held by the child if the orchestrator itself is killed.
            result = subprocess.run(command, cwd=ROOT, check=False, pass_fds=(lock_fd,))
            current["returncode"] = result.returncode
            current["status"] = "failed" if result.returncode else "complete"
            _write_status(output, state)
            if result.returncode:
                raise RuntimeError(f"{spec.name} exited with status {result.returncode}.")
            current = None
        return 0
    except KeyboardInterrupt:
        if current is not None:
            current["status"] = "interrupted"
        state["error"] = "Sweep interrupted."
        return 130
    except (ValueError, RuntimeError, OSError) as exc:
        if current is not None:
            current["status"] = "failed"
        state["error"] = str(exc)
        print(exc, file=sys.stderr)
        return 1
    finally:
        _write_status(output, state)
        requests = budget.totals()
        write_json(output / "spend.json", {
            "budget_db": str(budget.path), "limit_usd": budget_usd,
            "committed_usd": sum(row["usd"] for row in requests),
            "reserved_usd": sum(row["usd"] for row in requests if row["status"] == "reserved"),
            "requests": requests,
        })


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget-usd", type=float, default=9.50)
    parser.add_argument("--suites", nargs="+", choices=(*SUITES, "all"), default=["all"])
    parser.add_argument("--mode", choices=("plan", "live"), default="plan")
    args = parser.parse_args(argv)
    if not 0 < args.budget_usd <= MAX_SWEEP_USD:
        parser.error(f"--budget-usd must be in (0, {MAX_SWEEP_USD}].")
    runs = [run for run in RUNS if "all" in args.suites or run.suite in args.suites]
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".sweep.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("Another sweep is using this output directory.")
        plan = {
            "cwd": str(ROOT), "budget_usd": args.budget_usd,
            "budget_db": str(output / "api_budget.db"), "embedding_cache": str(EMBEDDING_CACHE),
            "runs": [
                {"suite": spec.suite, "name": spec.name, "models": list(spec.models),
                 "command": _command(spec, output, args.budget_usd)}
                for spec in runs
            ],
        }
        write_json(output / "sweep_plan.json", plan)
        if args.mode == "plan":
            print(f"cd {shlex.quote(str(ROOT))}")
            for entry in plan["runs"]:
                print(shlex.join(entry["command"]))
            return 0
        return _live(output, runs, args.budget_usd, lock.fileno())


if __name__ == "__main__":
    raise SystemExit(main())
