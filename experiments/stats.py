"""Statistical analysis, LaTeX booktabs tables, and SVG plots for MemCanvas paper experiments.

Zero third-party numeric dependencies: implements deterministic percentile bootstrap 95% CIs,
exact two-sided paired sign / McNemar tests, pooled and per-model summary tables, and crisp
vector SVG scaling plots directly from structured experiment records.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BootstrapCI:
    mean: float
    ci_low: float
    ci_high: float
    std: float
    n: int


@dataclass(frozen=True)
class PairedSignTest:
    wins: int
    losses: int
    ties: int
    mean_diff: float
    p_value: float
    n_pairs: int


def bootstrap_ci(
    values: list[float],
    *,
    n_resamples: int = 5000,
    alpha: float = 0.05,
    seed: int = 42,
) -> BootstrapCI:
    """Compute sample mean, sample std, and percentile bootstrap (1-alpha) CI."""
    n = len(values)
    if n == 0:
        return BootstrapCI(mean=0.0, ci_low=0.0, ci_high=0.0, std=0.0, n=0)
    mean = sum(values) / n
    if n == 1:
        return BootstrapCI(mean=mean, ci_low=mean, ci_high=mean, std=0.0, n=1)
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    std = math.sqrt(max(0.0, var))

    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        sample_sum = 0.0
        for _ in range(n):
            sample_sum += values[rng.randrange(n)]
        means.append(sample_sum / n)
    means.sort()
    lo_idx = max(0, int(math.floor((alpha / 2.0) * (n_resamples - 1))))
    hi_idx = min(n_resamples - 1, int(math.ceil((1.0 - alpha / 2.0) * (n_resamples - 1))))
    return BootstrapCI(mean=mean, ci_low=means[lo_idx], ci_high=means[hi_idx], std=std, n=n)


def paired_exact_sign_test(
    a_values: list[float],
    b_values: list[float],
    *,
    tol: float = 1e-12,
) -> PairedSignTest:
    """Exact two-sided binomial sign test (identical to exact McNemar for binary outcomes)."""
    if len(a_values) != len(b_values):
        raise ValueError("Paired lists must have identical length")
    n = len(a_values)
    if n == 0:
        return PairedSignTest(wins=0, losses=0, ties=0, mean_diff=0.0, p_value=1.0, n_pairs=0)

    wins = 0
    losses = 0
    ties = 0
    diff_sum = 0.0
    for a, b in zip(a_values, b_values, strict=True):
        diff = a - b
        diff_sum += diff
        if diff > tol:
            wins += 1
        elif diff < -tol:
            losses += 1
        else:
            ties += 1

    discordant = wins + losses
    if discordant == 0:
        p_val = 1.0
    else:
        k = min(wins, losses)
        tail = sum(math.comb(discordant, i) for i in range(k + 1)) / (2**discordant)
        p_val = min(1.0, 2.0 * tail)
    return PairedSignTest(
        wins=wins,
        losses=losses,
        ties=ties,
        mean_diff=diff_sum / n,
        p_value=p_val,
        n_pairs=n,
    )


def _sig_stars(p_value: float) -> str:
    if p_value < 0.01:
        return "**"
    if p_value < 0.05:
        return "*"
    return ""


def _fmt_pct_ci(ci: BootstrapCI) -> str:
    return f"{ci.mean * 100:.1f}% [{ci.ci_low * 100:.1f}, {ci.ci_high * 100:.1f}]"


def _fmt_num_ci(ci: BootstrapCI, decimals: int = 2) -> str:
    return (
        f"{ci.mean:.{decimals}f} "
        f"[{ci.ci_low:.{decimals}f}, {ci.ci_high:.{decimals}f}]"
    )


def compute_paired_comparisons(
    records: list[dict[str, Any]],
    *,
    reference_backend: str = "memcanvas",
    metric: str = "task_success",
    higher_is_better: bool = True,
) -> dict[str, PairedSignTest]:
    """Match exact `(suite, scale_label, model, seed, base_task_id)` tuples across backends."""
    by_key: dict[tuple[str, str, str, int, str], dict[str, float]] = defaultdict(dict)
    backends: set[str] = set()
    for r in records:
        key = (
            str(r["suite"]),
            str(r["scale_label"]),
            str(r["model"]),
            int(r["seed"]),
            str(r["task_id"]),
        )
        val = float(r[metric])
        bname = str(r["backend"])
        by_key[key][bname] = val
        backends.add(bname)

    results: dict[str, PairedSignTest] = {}
    for bname in sorted(backends):
        if bname == reference_backend:
            continue
        a_vals: list[float] = []
        b_vals: list[float] = []
        for mapping in by_key.values():
            if reference_backend in mapping and bname in mapping:
                if higher_is_better:
                    a_vals.append(mapping[reference_backend])
                    b_vals.append(mapping[bname])
                else:
                    a_vals.append(-mapping[reference_backend])
                    b_vals.append(-mapping[bname])
        results[bname] = paired_exact_sign_test(a_vals, b_vals)
    return results


def render_paper_markdown(
    records: list[dict[str, Any]],
    *,
    backends: list[str],
    models: list[str],
    seeds: list[int],
    rq3_rows: list[dict[str, Any]] | None = None,
) -> str:
    """Render a full Markdown statistical report with 95% Bootstrap CIs and paired tests."""
    lines: list[str] = [
        "# MemCanvas Multi-Model × Multi-Seed Statistical Benchmark Report",
        "",
        f"- **Models**: {', '.join(f'`{m}`' for m in models)}",
        f"- **Seeds**: {seeds} (`n_seeds={len(seeds)}`)",
        f"- **Total Evaluated Runs (RQ1/RQ2)**: {len(records)}",
        "",
        "## 1. Pooled Results Across All Models & Seeds (Mean [95% Bootstrap CI])",
        "",
        "| Suite / Scale | Backend | N | Success Rate [95% CI] | Constraint [95% CI] "
        "| Neg. Trans ↓ | Avg Tokens [95% CI] | Avg Tools | Cost (USD) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    scale_order: list[tuple[str, str]] = []
    for r in records:
        k = (str(r["suite"]), str(r["scale_label"]))
        if k not in groups:
            scale_order.append(k)
        groups[k].append(r)

    for suite, scale_label in scale_order:
        items = groups[(suite, scale_label)]
        for bname in backends:
            sub = [x for x in items if x["backend"] == bname]
            if not sub:
                continue
            ci_succ = bootstrap_ci([1.0 if x["task_success"] else 0.0 for x in sub])
            ci_cons = bootstrap_ci([float(x["constraint_satisfaction"]) for x in sub])
            ci_neg = bootstrap_ci([float(x["negative_transfer_rate"]) for x in sub])
            ci_tok = bootstrap_ci([float(x["total_llm_tokens"]) for x in sub])
            avg_tools = sum(float(x["total_tool_calls"]) for x in sub) / len(sub)
            tot_usd = sum(float(x["estimated_cost_usd"]) for x in sub)
            tok_ci = f"{ci_tok.mean:.0f} [{ci_tok.ci_low:.0f}, {ci_tok.ci_high:.0f}]"
            lines.append(
                f"| {suite} · {scale_label} | `{bname}` | {len(sub)} "
                f"| {_fmt_pct_ci(ci_succ)} | {_fmt_num_ci(ci_cons)} "
                f"| {ci_neg.mean:.2f} | {tok_ci} | {avg_tools:.1f} | ${tot_usd:.4f} |"
            )

    # Paired exact sign / McNemar tests (MemCanvas vs each baseline)
    lines.extend(
        [
            "",
            "## 2. Paired Exact Significance Tests (`memcanvas` vs Baselines)",
            "",
            "| Baseline | Metric | Pairs | Win-Loss-Tie | Mean Δ (`memcanvas` − base) "
            "| Exact Two-Sided p |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for metric, label, hib in (
        ("task_success", "Task Success", True),
        ("constraint_satisfaction", "Constraint Sat.", True),
        ("total_llm_tokens", "Token Efficiency (lower=better)", False),
    ):
        paired = compute_paired_comparisons(
            records, reference_backend="memcanvas", metric=metric, higher_is_better=hib
        )
        for bname in backends:
            if bname == "memcanvas" or bname not in paired:
                continue
            res = paired[bname]
            delta_str = (
                f"{res.mean_diff:+.3f}" if hib else f"{-res.mean_diff:+.0f} tok"
            )
            stars = _sig_stars(res.p_value)
            lines.append(
                f"| `{bname}` | {label} | {res.n_pairs} "
                f"| {res.wins}-{res.losses}-{res.ties} | {delta_str} "
                f"| {res.p_value:.4f}{stars} |"
            )

    # Per-model summary table
    lines.extend(
        [
            "",
            "## 3. Per-Model Breakdown (All Scales & Seeds Pooled)",
            "",
            "| Model | Backend | N | Success [95% CI] | Cite F1 | Neg. Trans ↓ "
            "| Avg Tokens | Avg Tools | Cost (USD) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for m in models:
        for bname in backends:
            sub = [x for x in records if x["model"] == m and x["backend"] == bname]
            if not sub:
                continue
            ci_succ = bootstrap_ci([1.0 if x["task_success"] else 0.0 for x in sub])
            f1 = sum(float(x["citation_f1"]) for x in sub) / len(sub)
            neg = sum(float(x["negative_transfer_rate"]) for x in sub) / len(sub)
            tok = sum(float(x["total_llm_tokens"]) for x in sub) / len(sub)
            tools = sum(float(x["total_tool_calls"]) for x in sub) / len(sub)
            usd = sum(float(x["estimated_cost_usd"]) for x in sub)
            lines.append(
                f"| `{m}` | `{bname}` | {len(sub)} | {_fmt_pct_ci(ci_succ)} "
                f"| {f1:.2f} | {neg:.2f} | {tok:.0f} | {tools:.1f} | ${usd:.4f} |"
            )

    if rq3_rows:
        lines.extend(
            [
                "",
                "## 4. RQ3 Multi-Agent Mid-Flight Refutation Propagation",
                "",
                "| Model | Method | Consistency | Agents Woken | Redundant ↓ "
                "| LLM Calls | Tokens | Tools | Cost (USD) |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in rq3_rows:
            lines.append(
                f"| `{r['model']}` | `{r['method']}` "
                f"| {'PASS' if r['consistency_pass'] else 'FAIL'} "
                f"| {r['agents_invoked']} | {r['redundant_worker_invocations']} "
                f"| {r['total_llm_calls']} | {r['total_tokens']} | {r['total_tool_calls']} "
                f"| ${r['estimated_cost_usd']:.5f} |"
            )

    lines.append("")
    return "\n".join(lines)


def render_paper_latex(
    records: list[dict[str, Any]],
    *,
    backends: list[str],
) -> str:
    """Export an ACL/IJCAI/ICML-ready booktabs LaTeX table with 95% Bootstrap CIs."""
    pretty_name = {
        "memcanvas": r"\textbf{MemCanvas (Ours)}",
        "modular_graph": "ModularGraph (Ablation)",
        "flat_graph": "FlatGraph",
        "filesystem": "Filesystem",
    }
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    scale_order: list[tuple[str, str]] = []
    for r in records:
        k = (str(r["suite"]), str(r["scale_label"]))
        if k not in groups:
            scale_order.append(k)
        groups[k].append(r)

    paired_succ = compute_paired_comparisons(
        records, reference_backend="memcanvas", metric="task_success", higher_is_better=True
    )

    tex: list[str] = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\small",
        r"\begin{tabular}{llrrrrr}",
        r"\toprule",
        r"\textbf{Regime} & \textbf{Backend} & \textbf{Success (\%)} & \textbf{Constraint} "
        r"& \textbf{Neg. Trans.$\downarrow$} & \textbf{Tokens$\downarrow$} "
        r"& \textbf{Tools$\downarrow$} \\",
        r"\midrule",
    ]
    for g_idx, (suite, scale_label) in enumerate(scale_order):
        items = groups[(suite, scale_label)]
        regime = f"{suite} ({scale_label})".replace("_", r"\_").replace("~", r"$\sim$")
        # Identify best success in this regime for bolding.
        succ_by_b: dict[str, BootstrapCI] = {}
        for bname in backends:
            sub = [x for x in items if x["backend"] == bname]
            if sub:
                succ_by_b[bname] = bootstrap_ci([1.0 if x["task_success"] else 0.0 for x in sub])
        best_succ = max((ci.mean for ci in succ_by_b.values()), default=-1.0)

        for row_idx, bname in enumerate(backends):
            sub = [x for x in items if x["backend"] == bname]
            if not sub:
                continue
            ci_s = succ_by_b[bname]
            ci_c = bootstrap_ci([float(x["constraint_satisfaction"]) for x in sub])
            neg = sum(float(x["negative_transfer_rate"]) for x in sub) / len(sub)
            tok = sum(float(x["total_llm_tokens"]) for x in sub) / len(sub)
            tools = sum(float(x["total_tool_calls"]) for x in sub) / len(sub)

            s_str = f"{ci_s.mean * 100:.1f} [{ci_s.ci_low * 100:.0f}, {ci_s.ci_high * 100:.0f}]"
            if abs(ci_s.mean - best_succ) < 1e-9:
                s_str = rf"\textbf{{{s_str}}}"
            reg_cell = regime if row_idx == 0 else ""
            b_cell = pretty_name.get(bname, bname.replace("_", r"\_"))
            tex.append(
                f"{reg_cell} & {b_cell} & {s_str} & {ci_c.mean:.2f} "
                f"& {neg:.2f} & {tok/1000:.1f}k & {tools:.1f} \\\\"
            )
        if g_idx < len(scale_order) - 1:
            tex.append(r"\midrule")

    # Add pooled paired significance note
    sig_notes: list[str] = []
    for bname, res in paired_succ.items():
        sig_notes.append(
            f"vs {bname.replace('_', ' ')}: W-L-T={res.wins}-{res.losses}-{res.ties} "
            f"($p={res.p_value:.3f}$)"
        )
    note_str = "; ".join(sig_notes)
    tex.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
            (
                r"\caption{Pooled multi-model, multi-seed evaluation on SciCanvas-Bench "
                r"(mean with 95\% bootstrap CI). Paired exact sign test on Task Success "
                f"for MemCanvas {note_str}.}}"
            ),
            r"\label{tab:scicanvas-main}",
            r"\end{table*}",
            "",
        ]
    )
    return "\n".join(tex)


def render_scaling_svg(
    records: list[dict[str, Any]],
    *,
    backends: list[str],
    title: str = "SciCanvas-Bench Scaling: Task Success & Token Cost vs. Corpus Size",
) -> str:
    """Render a clean, dependency-free two-panel publication vector SVG figure."""
    palette = {
        "memcanvas": "#2563eb",
        "modular_graph": "#059669",
        "flat_graph": "#d97706",
        "filesystem": "#dc2626",
    }
    labels = {
        "memcanvas": "MemCanvas (Ours)",
        "modular_graph": "ModularGraph",
        "flat_graph": "FlatGraph",
        "filesystem": "Filesystem",
    }

    # Aggregate numeric x-axis (`avg_papers`) per scale_label.
    scale_x: dict[str, float] = {}
    by_scale_b: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        sl = str(r["scale_label"])
        scale_x[sl] = float(r.get("avg_papers", 10.0))
        by_scale_b[(sl, str(r["backend"]))].append(r)

    ordered_scales = sorted(scale_x.keys(), key=lambda s: scale_x[s])
    if not ordered_scales:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="120"></svg>'

    xs = [scale_x[s] for s in ordered_scales]
    x_min = min(xs)
    x_max = max(xs) if max(xs) > min(xs) else min(xs) + 10.0

    # Determine max tokens for panel 2 y-axis.
    max_tok = 1000.0
    for sl in ordered_scales:
        for b in backends:
            sub = by_scale_b.get((sl, b), [])
            if sub:
                ci = bootstrap_ci([float(r["total_llm_tokens"]) for r in sub], n_resamples=500)
                max_tok = max(max_tok, ci.ci_high * 1.1)

    w, h = 920, 380
    p1_x0, p1_x1 = 70, 420
    p2_x0, p2_x1 = 520, 870
    y0, y1 = 70, 300

    def map_x(val: float, x_left: float, x_right: float) -> float:
        return x_left + (val - x_min) / (x_max - x_min) * (x_right - x_left)

    def map_y_pct(val: float) -> float:
        return y1 - max(0.0, min(1.0, val)) * (y1 - y0)

    def map_y_tok(val: float) -> float:
        return y1 - max(0.0, min(1.0, val / max_tok)) * (y1 - y0)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" style="font-family: -apple-system, BlinkMacSystemFont, '
        f'Segoe UI, Helvetica, Arial, sans-serif; background: #ffffff;">',
        f'<text x="{w / 2:.1f}" y="28" text-anchor="middle" font-size="15" '
        f'font-weight="700" fill="#0f172a">{title}</text>',
    ]

    # Draw axes & grids for Panel 1 (Success Rate) and Panel 2 (Avg Tokens)
    for px0, px1, ptitle, y_ticks, is_pct in (
        (p1_x0, p1_x1, "(a) Task Success Rate (%, ↑)", [0.0, 0.25, 0.5, 0.75, 1.0], True),
        (
            p2_x0,
            p2_x1,
            "(b) Total LLM Tokens per Task (↓)",
            [0.0, 0.25 * max_tok, 0.5 * max_tok, 0.75 * max_tok, max_tok],
            False,
        ),
    ):
        parts.append(
            f'<text x="{(px0 + px1) / 2:.1f}" y="54" text-anchor="middle" font-size="12.5" '
            f'font-weight="600" fill="#334155">{ptitle}</text>'
        )
        for yt in y_ticks:
            yy = map_y_pct(yt) if is_pct else map_y_tok(yt)
            lbl = f"{yt * 100:.0f}%" if is_pct else f"{yt / 1000:.0f}k"
            parts.append(
                f'<line x1="{px0}" y1="{yy:.1f}" x2="{px1}" y2="{yy:.1f}" '
                f'stroke="#e2e8f0" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{px0 - 8}" y="{yy + 4:.1f}" text-anchor="end" '
                f'font-size="10.5" fill="#64748b">{lbl}</text>'
            )
        parts.append(
            f'<line x1="{px0}" y1="{y1}" x2="{px1}" y2="{y1}" stroke="#475569" stroke-width="1.2"/>'
        )
        parts.append(
            f'<line x1="{px0}" y1="{y0}" x2="{px0}" y2="{y1}" stroke="#475569" stroke-width="1.2"/>'
        )
        for sl in ordered_scales:
            xx = map_x(scale_x[sl], px0, px1)
            parts.append(
                f'<line x1="{xx:.1f}" y1="{y1}" x2="{xx:.1f}" y2="{y1 + 5}" '
                f'stroke="#475569" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{xx:.1f}" y="{y1 + 19}" text-anchor="middle" '
                f'font-size="10.5" fill="#475569">{scale_x[sl]:.0f}p</text>'
            )
        parts.append(
            f'<text x="{(px0 + px1) / 2:.1f}" y="{y1 + 36}" text-anchor="middle" '
            f'font-size="11" fill="#475569">Corpus Size (papers / task)</text>'
        )

    # Plot curves + 95% CI vertical error bars for each backend
    for b in backends:
        color = palette.get(b, "#475569")
        pts_succ: list[tuple[float, float, float, float]] = []
        pts_tok: list[tuple[float, float, float, float]] = []
        for sl in ordered_scales:
            sub = by_scale_b.get((sl, b), [])
            if not sub:
                continue
            ci_s = bootstrap_ci([1.0 if r["task_success"] else 0.0 for r in sub], n_resamples=1000)
            ci_t = bootstrap_ci([float(r["total_llm_tokens"]) for r in sub], n_resamples=1000)
            pts_succ.append(
                (
                    map_x(scale_x[sl], p1_x0, p1_x1),
                    map_y_pct(ci_s.mean),
                    map_y_pct(ci_s.ci_low),
                    map_y_pct(ci_s.ci_high),
                )
            )
            pts_tok.append(
                (
                    map_x(scale_x[sl], p2_x0, p2_x1),
                    map_y_tok(ci_t.mean),
                    map_y_tok(ci_t.ci_low),
                    map_y_tok(ci_t.ci_high),
                )
            )

        for pts in (pts_succ, pts_tok):
            if not pts:
                continue
            if len(pts) > 1:
                poly = " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in pts)
                stroke_w = "2.6" if b == "memcanvas" else "1.9"
                dash = ' stroke-dasharray="5,3"' if b == "filesystem" else ""
                parts.append(
                    f'<polyline fill="none" stroke="{color}" stroke-width="{stroke_w}"{dash} '
                    f'points="{poly}"/>'
                )
            for x, y, ylo, yhi in pts:
                parts.append(
                    f'<line x1="{x:.1f}" y1="{ylo:.1f}" x2="{x:.1f}" y2="{yhi:.1f}" '
                    f'stroke="{color}" stroke-opacity="0.45" stroke-width="1.6"/>'
                )
                parts.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{color}" '
                    f'stroke="#ffffff" stroke-width="1.2"/>'
                )

    # Bottom Legend
    lx = 160
    ly = 362
    for b in backends:
        color = palette.get(b, "#475569")
        parts.append(
            f'<line x1="{lx}" y1="{ly - 4}" x2="{lx + 22}" y2="{ly - 4}" '
            f'stroke="{color}" stroke-width="2.5"/>'
        )
        parts.append(f'<circle cx="{lx + 11}" cy="{ly - 4}" r="3.2" fill="{color}"/>')
        parts.append(
            f'<text x="{lx + 28}" y="{ly}" font-size="11.5" fill="#1e293b">'
            f"{labels.get(b, b)}</text>"
        )
        lx += 165

    parts.append("</svg>")
    return "\n".join(parts)
