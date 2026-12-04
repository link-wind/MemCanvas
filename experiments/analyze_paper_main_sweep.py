"""Analyze the main-track sweep offline and export paper tables and vector figures."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field
from html import escape
from pathlib import Path
from statistics import mean
from typing import Any

from experiments.run_autonomous import model_output_name, write_json
from experiments.run_longmemeval import _checkpoint_path
from experiments.run_paper_main_sweep import RUNS, SUITES
from experiments.stats import bootstrap_ci, paired_exact_sign_test

BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 42
OUTCOMES = {
    "autonomous": "Task pass",
    "scicanvas_hard": "Task pass",
    "rq3": "Consistency pass",
    "longmemeval": "Answer accuracy",
    "real_scicanvas": "Task pass",
    "overall": "Suite-defined success",
}


@dataclass(frozen=True)
class Observation:
    suite: str
    model: str
    task: str
    arm: str
    values: dict[str, float] = field(default_factory=dict)
    status: str = "complete"

    @property
    def key(self) -> tuple[str, str, str, str]:
        return self.suite, self.model, self.task, self.arm


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_bytes()) if path.is_file() else {}


def _cost(values: dict[str, float], prefix: str, cost: dict[str, Any]) -> None:
    if cost:
        values.setdefault(f"{prefix}_tokens", cost["prompt_tokens"] + cost["completion_tokens"])
        values.setdefault(f"{prefix}_usd", cost["estimated_cost_usd"])


def _observation(
    suite: str, model: str, task: str, arm: str, result: dict[str, Any],
) -> Observation:
    status = result.get("status", "complete")
    if status != "complete":
        return Observation(suite, model, task, arm, status=status)

    run = result.get("run", {})
    score = result.get("score", {})
    if suite == "rq3":
        values = {
            "success": result["consistency_pass"],
            "query_tokens": result["total_tokens"],
            "query_usd": result["estimated_cost_usd"],
            **{key: result[key] for key in (
                "exact_scope_match", "exact_wave_scope_match", "wake_precision", "wake_recall",
                "redundant_worker_invocations", "agents_invoked", "total_llm_calls",
                "total_tool_calls",
            ) if key in result},
        }
    elif suite == "longmemeval":
        values = {
            "success": score["final_correct"], "judged": score.get("judge_correct") is not None,
            "session_recall": score.get("session_recall"), "token_f1": score.get("token_f1"),
        }
    elif suite == "real_scicanvas":
        expected = score["expected_criteria"]
        values = {
            "success": score["passed"],
            "criteria_supported": score["supported_criteria"] / expected if expected else None,
            "paper_coverage": score["paper_coverage"],
            "hallucination_rate": score.get("hallucination_rate"),
        }
    else:
        values = {
            "success": score["task_success"],
            "query_tokens": score["total_llm_tokens"],
            "query_usd": score["estimated_cost_usd"],
            **{key: score[key] for key in (
                "constraint_satisfaction", "conflict_detection_rate", "citation_f1",
                "negative_transfer_rate", "missed_expansion_rate", "total_tool_calls",
            ) if key in score},
        }
        for key in ("authoring_tokens", "authoring_usd"):
            if key in result:
                values[key] = result[key]
    if run:
        values["steps"] = run["steps_taken"]
    for prefix, cost in (("query", run.get("cost", {})), ("index", result.get("indexing", {})),
                         ("judge", result.get("judging", {}))):
        _cost(values, prefix, cost)
    return Observation(
        suite, model, task, arm, {key: float(value) for key, value in values.items()
                                  if value is not None},
    )


def _hard_rows(path: Path, models: tuple[str, ...]) -> Iterator[dict[str, Any]]:
    yield from _read(path / "results.json").get("rows", [])
    for model in models:
        key = hashlib.sha256(model.encode()).hexdigest()[:16]
        for checkpoint in sorted(path.glob(f"checkpoints/*/{key}/*/*/*/result.json")):
            result = _read(checkpoint)
            yield dict(model=model, task_id=checkpoint.parents[2].name,
                       backend=checkpoint.parent.name, result=result)


def _longmem_rows(path: Path) -> Iterator[tuple[str, str, str, dict[str, Any]]]:
    for model, tasks in _read(path / "results.json").get("results", {}).items():
        for task, arms in tasks.items():
            for arm, result in arms.items():
                yield model, task, arm, result
    # LongMemEval hashes the checkpoint key. The manifest gives its three components.
    manifest = _read(path / "manifest.json")
    for model in manifest.get("models", []):
        for task in manifest["tasks"]:
            for arm in manifest["backends"]:
                checkpoint = _checkpoint_path(path, model, task, arm)
                if checkpoint.is_file():
                    yield model, task, arm, _read(checkpoint)


def _load(
    directory: Path,
) -> tuple[list[Observation], list[dict[str, Any]], dict[str, Any]]:
    observations = {}
    audits = []
    coverage = {}
    state = _read(directory / "sweep_status.json").get("runs", {})
    for spec in RUNS:
        suite, name = spec.suite, spec.name
        path = directory / name
        rows = []
        if suite == "autonomous":
            manifest = _read(path / "manifest.json")
            models = [profile["model_id"] for profile in manifest.get("models", [])] or spec.models
            for model in models:
                arm_path = path / model_output_name(model, models)
                results = _read(arm_path / "results.json")
                audit_path = arm_path / "audit.json"
                audit = json.loads(audit_path.read_bytes()) if audit_path.is_file() else (
                    results.get("audit", [])
                )
                audits.extend({"run": name, "model": model, **topic} for topic in audit)
                arms = results.get("results", {})
                arms.update({p.stem.removeprefix("compose_"): _read(p)
                             for p in sorted(arm_path.glob("compose_*.json"))})
                rows.extend(_observation(suite, model, name, arm, result)
                            for arm, result in arms.items())
        elif suite == "scicanvas_hard":
            rows.extend(_observation(suite, row["model"], row["task_id"], row["backend"],
                                     row["result"]) for row in _hard_rows(path, spec.models))
        elif suite == "rq3":
            source = _read(path / "results.json").get("rows", [])
            source.extend(_read(p) for p in sorted(path.glob("checkpoints/*/*/*/*.json")))
            for row in source:
                method = row["method"]
                arm = "memcanvas" if method == "memcanvas_scoped" else method
                rows.append(_observation(suite, row["model"], row["topology"], arm, row))
        elif suite == "longmemeval":
            rows.extend(_observation(suite, *row) for row in _longmem_rows(path))
        elif suite == "real_scicanvas":
            source = _read(path / "results.json").get("results", [])
            source.extend(row for p in sorted(path.glob("*/*/*.json"))
                          if (row := _read(p)).get("status") == "complete")
            rows.extend(_observation(suite, row["model"], row["task_id"], row["backend"], row)
                        for row in source)
        found = {row.key: row for row in rows}
        observations.update(found)
        coverage[name] = {
            "status": state.get(name, {}).get("status", "untracked"),
            "completed": sum(row.status == "complete" for row in found.values()),
            "context_limit": sum(row.status == "context_limit" for row in found.values()),
        }
    return sorted(observations.values(), key=lambda row: row.key), audits, coverage


def _ci(values: list[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    return asdict(bootstrap_ci(values, n_resamples=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED))


def _summarize(rows: list[Observation]) -> dict[str, Any]:
    arms = defaultdict(list)
    for row in rows:
        arms[row.arm].append(row)
    summaries = {}
    for arm, items in sorted(arms.items()):
        metrics = defaultdict(list)
        for item in items:
            for name, value in item.values.items():
                metrics[name].append(value)
        summaries[arm] = {
            "n_complete": sum(row.status == "complete" for row in items),
            "n_context_limit": sum(row.status == "context_limit" for row in items),
            "success_ci": _ci(metrics.pop("success", [])),
            "metrics": {
                name: {"mean": mean(values), "n": len(values), "total": sum(values)}
                for name, values in sorted(metrics.items())
            },
        }
    return summaries


def _compare(rows: list[Observation]) -> dict[str, Any]:
    outcomes = defaultdict(dict)
    for row in rows:
        if "success" in row.values:
            outcomes[row.arm][row.key[:3]] = row.values["success"]
    reference = outcomes.pop("memcanvas", {})
    comparisons = {}
    for arm, values in sorted(outcomes.items()):
        pairs = sorted(reference.keys() & values.keys())
        left = [reference[key] for key in pairs]
        right = [values[key] for key in pairs]
        comparisons[arm] = {
            **asdict(paired_exact_sign_test(left, right)),
            "delta_ci": _ci([a - b for a, b in zip(left, right, strict=True)]),
        }
        if not pairs:
            comparisons[arm]["p_value"] = None
    return comparisons


def _scope(rows: list[Observation]) -> dict[str, Any]:
    models = defaultdict(list)
    for row in rows:
        models[row.model].append(row)
    return {
        "pooled": _summarize(rows),
        "per_model": {model: _summarize(data) for model, data in sorted(models.items())},
        "comparisons": {
            "pooled": _compare(rows),
            "per_model": {model: _compare(data) for model, data in sorted(models.items())},
        },
    }


def _audit_metrics(audits: list[dict[str, Any]]) -> dict[str, Any]:
    def counts(rows: list[dict[str, Any]]) -> dict[str, Any]:
        sums = {key: sum(row.get(key, 0) for row in rows) for key in (
            "ground_count", "extracted_count", "authored_risk_count", "omission_count",
            "rescued_count",
        )}
        omitted, risks = sums["omission_count"], sums["authored_risk_count"]
        return {
            **sums, "topics": len(rows),
            "omission_rate": omitted / risks if risks else None,
            "rescue_rate": sums["rescued_count"] / omitted if omitted else None,
        }

    runs = {}
    for run in sorted({row["run"] for row in audits}):
        items = [row for row in audits if row["run"] == run]
        runs[run] = {
            "pooled": counts(items),
            "per_model": {
                model: counts([row for row in items if row["model"] == model])
                for model in sorted({row["model"] for row in items})
            },
        }
    return {"pooled": counts(audits), "by_run": runs}


def _success(summary: dict[str, Any]) -> str:
    ci = summary["success_ci"]
    if ci is None:
        return "—"
    return f"{ci['mean'] * 100:.1f} [{ci['ci_low'] * 100:.1f}, {ci['ci_high'] * 100:.1f}]"


def _metric(summary: dict[str, Any], name: str, fmt: str) -> str:
    value = summary["metrics"].get(name)
    return format(value["mean"], fmt) if value else "—"


def _delta(ci: dict[str, Any]) -> str:
    return (
        f"{ci['mean'] * 100:+.1f} "
        f"[{ci['ci_low'] * 100:+.1f}, {ci['ci_high'] * 100:+.1f}]"
    )


def _report(metrics: dict[str, Any]) -> str:
    lines = [
        "# Main-track paper sweep", "",
        "Success is task pass, answer accuracy, or RQ3 consistency pass as indicated below. "
        "Overall values pool available items across suites with different sample sizes. "
        "RQ3 maps MemCanvas scoped propagation to `memcanvas`.",
        "",
        "Paired deltas use MemCanvas minus baseline on jointly completed items in the same "
        "suite, model and task (or topology). The autonomous task key includes the compression "
        "regime. Intervals use 2,000 percentile bootstrap replicates (seed 42). "
        "McNemar tests are exact, two-sided and unadjusted. Context-limit rows are counted "
        "outside the accuracy and pair denominators.",
        "", "## Run coverage", "",
        "| Run | Status | Complete | Context limited |", "|---|---|---:|---:|",
    ]
    for run, entry in metrics["coverage"].items():
        lines.append(
            f"| {run} | {entry['status']} | {entry['completed']} | {entry['context_limit']} |"
        )
    for suite, scope in {**metrics["suites"], "overall": metrics["overall"]}.items():
        lines.extend([
            "", f"## {suite} · {OUTCOMES[suite]}", "",
            "| Model | Arm | N | Context limited | Success % [95% CI] | Mean query tokens "
            "| Mean query USD |",
            "|---|---|---:|---:|---:|---:|---:|",
        ])
        for model, arms in {"Pooled": scope["pooled"], **scope["per_model"]}.items():
            for arm, summary in arms.items():
                tokens = _metric(summary, "query_tokens", ",.0f")
                usd = _metric(summary, "query_usd", ".5f")
                lines.append(
                    f"| {model} | {arm} | {summary['n_complete']} | {summary['n_context_limit']} | "
                    f"{_success(summary)} | {tokens} | {usd} |"
                )
        lines.extend([
            "", "| Baseline | Pairs | Win–loss–tie | Δ pp [95% CI] | Exact McNemar p |",
            "|---|---:|---:|---:|---:|",
        ])
        for arm, pair in scope["comparisons"]["pooled"].items():
            ci = pair["delta_ci"]
            if ci is None:
                lines.append(f"| {arm} | 0 | — | — | — |")
                continue
            lines.append(
                f"| {arm} | {pair['n_pairs']} | {pair['wins']}–{pair['losses']}–{pair['ties']} | "
                f"{_delta(ci)} | {pair['p_value']:.4g} |"
            )
    lines.extend([
        "", "## Silent omissions and linter rescue", "",
        "| Run | Model | Audited topics | Omissions / authored risks | Rescued / omissions |",
        "|---|---|---:|---:|---:|",
    ])
    for run, entry in metrics["silent_omissions"]["by_run"].items():
        for model, audit in {"Pooled": entry["pooled"], **entry["per_model"]}.items():
            omitted = audit["omission_count"]
            lines.append(
                f"| {run} | {model} | {audit['topics']} | {omitted}/{audit['authored_risk_count']} "
                f"| {audit['rescued_count']}/{omitted} |"
            )
    return "\n".join(lines) + "\n"


def _latex(metrics: dict[str, Any]) -> str:
    def esc(value: str) -> str:
        return value.replace("_", r"\_").replace("%", r"\%").replace("&", r"\&")

    lines = [r"% Requires \usepackage{booktabs}."]
    for suite, scope in metrics["suites"].items():
        lines.extend([
            r"\begin{table}[t]", r"\centering", r"\small", r"\begin{tabular}{lrrrr}",
            r"\toprule",
            r"Arm & $N$ & Success (\%) [95\% CI] & Tokens & USD \\",
            r"\midrule",
        ])
        for arm, summary in scope["pooled"].items():
            tokens = _metric(summary, "query_tokens", ",.0f").replace("—", "--")
            usd = _metric(summary, "query_usd", ".5f").replace("—", "--")
            success = _success(summary).replace("—", "--")
            lines.append(f"{esc(arm)} & {summary['n_complete']} & {success} & {tokens} "
                         f"& {usd} " + r"\\")
        lines.extend([
            r"\bottomrule", r"\end{tabular}",
            rf"\caption{{{esc(suite)}. {OUTCOMES[suite]} and mean query cost across completed "
            r"items. Intervals use 2,000 bootstrap resamples.}",
            rf"\label{{tab:main-{suite.replace('_', '-')}}}", r"\end{table}", "",
        ])
        pairs = {arm: pair for arm, pair in scope["comparisons"]["pooled"].items()
                 if pair["n_pairs"]}
        if not pairs:
            continue
        lines.extend([
            r"\begin{table}[t]", r"\centering", r"\small", r"\begin{tabular}{lrrr}",
            r"\toprule", r"Baseline & Pairs & $\Delta$ pp [95\% CI] & $p$ \\", r"\midrule",
        ])
        for arm, pair in pairs.items():
            lines.append(f"{esc(arm)} & {pair['n_pairs']} & {_delta(pair['delta_ci'])} "
                         f"& {pair['p_value']:.4g} " + r"\\")
        lines.extend([
            r"\bottomrule", r"\end{tabular}",
            rf"\caption{{{esc(suite)}. Paired differences in success (MemCanvas minus baseline). "
            r"Exact two-sided McNemar $p$-values are unadjusted.}",
            rf"\label{{tab:main-paired-{suite.replace('_', '-')}}}", r"\end{table}", "",
        ])
    return "\n".join(lines)


@dataclass(frozen=True)
class Mark:
    label: str
    value: float
    low: float
    high: float
    color: str = "#155e75"


def _mark(label: str, estimate: dict[str, float] | None, color: str = "#155e75") -> Mark | None:
    if estimate is None:
        return None
    return Mark(label, estimate["mean"], estimate["ci_low"], estimate["ci_high"], color)


def _svg(
    title: str, xlabel: str, marks: list[Mark], bounds: tuple[float, float], ticks: list[float],
    tick_format: str,
) -> str:
    left, right, top = 345, 848, 56
    height = top + max(2, len(marks)) * 24
    vmin, vmax = bounds

    def x(value: float) -> float:
        return left + (value - vmin) / (vmax - vmin) * (right - left)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 {height + 66}" role="img">',
        f"<title>{escape(title)}</title>",
        f'<rect width="880" height="{height + 66}" fill="white"/>',
        '<g font-family="Helvetica, Arial, sans-serif" fill="#172b3b" font-size="12">',
        f'<text x="18" y="28" font-size="19" font-weight="bold">{escape(title)}</text>',
    ]
    if not marks:
        parts.append('<text x="18" y="66">No completed observations for this figure</text>')
    else:
        for tick in ticks:
            pos = x(tick)
            grid = "#8395a2" if tick == 0 else "#e0e7ec"
            parts.extend([
                f'<line x1="{pos:.2f}" x2="{pos:.2f}" y1="{top - 12}" y2="{height}" '
                f'stroke="{grid}"/>',
                f'<text x="{pos:.2f}" y="{height + 19}" text-anchor="middle">'
                f'{format(tick, tick_format)}</text>',
            ])
        for index, mark in enumerate(marks):
            y = top + index * 24
            parts.extend([
                f'<text x="{left - 12}" y="{y + 4}" text-anchor="end">{escape(mark.label)}</text>',
                f'<line x1="{x(mark.low):.2f}" x2="{x(mark.high):.2f}" y1="{y}" y2="{y}" '
                f'stroke="{mark.color}" stroke-width="2"/>',
                f'<circle cx="{x(mark.value):.2f}" cy="{y}" r="4" fill="{mark.color}"/>',
            ])
        parts.append(
            f'<text x="{(left + right) / 2}" y="{height + 45}" text-anchor="middle">'
            f'{escape(xlabel)}</text>'
        )
    return "\n".join([*parts, "</g>", "</svg>"]) + "\n"


def _figures(directory: Path, rows: list[Observation], metrics: dict[str, Any]) -> None:
    directory.mkdir(exist_ok=True)
    omission = []
    for run, entry in metrics["silent_omissions"]["by_run"].items():
        regime = "Four hop" if run == "s1a_four_hop" else "High compression"
        audit = entry["pooled"]
        for label, key, numerator, denominator, color in (
            ("Omitted", "omission_rate", "omission_count", "authored_risk_count", "#a64825"),
            ("Rescued", "rescue_rate", "rescued_count", "omission_count", "#155e75"),
        ):
            value = audit[key]
            if value is not None:
                count = f"{audit[numerator]}/{audit[denominator]}"
                omission.append(Mark(f"{regime} · {label} ({count})", value, value, value, color))

    hard = metrics["suites"]["scicanvas_hard"]["comparisons"]["pooled"]
    ablations = [
        mark for arm, pair in hard.items() if arm.startswith("without_")
        if (mark := _mark(f"{arm.replace('_', ' ')} (n={pair['n_pairs']})", pair["delta_ci"]))
    ]

    topology_rows = defaultdict(list)
    for row in rows:
        if row.suite == "rq3" and "redundant_worker_invocations" in row.values:
            topology_rows[row.task, row.arm].append(row.values["redundant_worker_invocations"])
    topologies = []
    for (topology, arm), values in sorted(topology_rows.items()):
        method = "Scoped" if arm == "memcanvas" else "Broadcast"
        label = f"{topology.replace('_', ' ')} · {method} (n={len(values)})"
        color = "#155e75" if arm == "memcanvas" else "#a64825"
        avg = mean(values)
        topologies.append(Mark(label, avg, avg, avg, color))

    longmem = metrics["suites"]["longmemeval"]["pooled"]
    efficiency = []
    for arm, summary in longmem.items():
        if tokens := summary["metrics"].get("query_tokens"):
            mark = _mark(f"{arm.replace('_', ' ')} (n={tokens['n']})", _ci([
                row.values["query_tokens"] for row in rows
                if row.suite == "longmemeval" and row.arm == arm and "query_tokens" in row.values
            ]))
            if mark:
                efficiency.append(mark)

    def count_axis(marks: list[Mark]) -> tuple[tuple[float, float], list[float]]:
        maximum = max(1.0, max((mark.high for mark in marks), default=0.0))
        step = max(1, int(maximum / 4) + 1)
        return (0.0, float(4 * step)), [float(i * step) for i in range(5)]

    proportions = (0.0, 1.0), [0.0, 0.25, 0.5, 0.75, 1.0]
    figures = (
        ("fig_silent_omission_rescue", "Silent omissions and linter rescue",
         "Share of authored risks (omission) or omissions (rescue)", omission, *proportions, ".0%"),
        ("fig_scicanvas_hard_ablations", "SciCanvas-Hard ablations",
         "Paired change in pass rate (MemCanvas minus ablation), 95% CI", ablations,
         (-1.0, 1.0), [-1.0, -0.5, 0.0, 0.5, 1.0], "+.0%"),
        ("fig_rq3_topologies", "Redundant workers by topology",
         "Mean redundant worker invocations per item", topologies, *count_axis(topologies), ",.0f"),
        ("fig_longmemeval_efficiency", "LongMemEval query efficiency",
         "Mean query tokens per available item, 95% CI", efficiency,
         *count_axis(efficiency), ",.0f"),
    )
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        plt = None

    for filename, title, xlabel, marks, bounds, ticks, tick_format in figures:
        if plt is None:
            (directory / f"{filename}.svg").write_text(
                _svg(title, xlabel, marks, bounds, ticks, tick_format), encoding="utf-8",
            )
            continue
        fig, ax = plt.subplots(figsize=(8.5, max(2, 1.4 + 0.25 * len(marks))), layout="constrained")
        ax.set_title(title, loc="left")
        if marks:
            for y, mark in enumerate(marks):
                ax.hlines(y, mark.low, mark.high, color=mark.color)
                ax.scatter(mark.value, y, color=mark.color, s=24)
            ax.set_yticks(range(len(marks)), [mark.label for mark in marks])
            ax.invert_yaxis()
            ax.set_xlim(*bounds)
            ax.set_xticks(ticks, [format(val, tick_format) for val in ticks])
            ax.set_xlabel(xlabel)
            ax.grid(axis="x", alpha=0.25)
            ax.spines[["top", "right"]].set_visible(False)
        else:
            ax.text(0.5, 0.5, "No completed observations for this figure", ha="center")
            ax.set_axis_off()
        fig.savefig(directory / f"{filename}.pdf")
        plt.close(fig)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sweep_dir", nargs="?", type=Path)
    parser.add_argument("--sweep-dir", dest="sweep_option", type=Path)
    args = parser.parse_args(argv)
    directory = args.sweep_option or args.sweep_dir
    if directory is None or not directory.is_dir():
        parser.error("Provide an existing sweep directory.")
    rows, audits, coverage = _load(directory)
    metrics = {
        "bootstrap": {"resamples": BOOTSTRAP_RESAMPLES, "seed": BOOTSTRAP_SEED, "level": 0.95},
        "outcomes": OUTCOMES,
        "coverage": coverage,
        "suites": {suite: _scope([row for row in rows if row.suite == suite]) for suite in SUITES},
        "overall": _scope(rows),
        "silent_omissions": _audit_metrics(audits),
    }
    write_json(directory / "paper_metrics.json", metrics)
    (directory / "paper_report.md").write_text(_report(metrics), encoding="utf-8")
    (directory / "paper_tables.tex").write_text(_latex(metrics), encoding="utf-8")
    _figures(directory / "figures", rows, metrics)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
