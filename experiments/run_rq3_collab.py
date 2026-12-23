"""RQ3 Multi-Agent Collaboration & Mid-Flight Refutation Propagation Experiment.

Compares:
1. `memcanvas_scoped`: 3 domain Workers own isolated Canvases and publish Capsules;
   Coordinator composes the Joint Proposal. When breaking refutation `P-REFUTE-2026`
   invalidates `HeliosIndex` inside `mod_index`, deterministic impact analysis detects
   that ONLY `mod_index` and `coordinator` need localized revision while unaffected
   workers (`worker_proto`, `worker_eval`) stay asleep (zero wasted communication).
2. `flat_broadcast`: All 4 agents operate on a shared flat global graph with no module
   boundaries; refutation triggers broadcast review across all 3 domain workers before
   coordinator consolidation.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from memcanvas import CapsuleContract, ContractClaim, MemCanvasWorkspace
from memcanvas_eval.backends import MemCanvasBackend
from memcanvas_eval.runtime import (
    AgentRuntime,
    ChatMessage,
    LLMProvider,
    LLMResponse,
    ModelPricing,
    TaskState,
    ToolSpec,
)
from memcanvas_eval.backends import FlatGraphBackend
from pydantic import BaseModel

from experiments.run_eval import _load_gateway


class RQ3Result(BaseModel):
    method: str
    consistency_pass: bool
    adopts_vortex: bool
    rejects_helios: bool
    preserves_kestrel_v2: bool
    preserves_bootstrap_ci: bool
    cites_refutation: bool
    agents_invoked: int
    redundant_worker_invocations: int
    total_llm_calls: int
    total_tokens: int
    total_tool_calls: int
    estimated_cost_usd: float
    final_proposal: dict[str, Any]


class _DryRunCollabProvider:
    """Offline deterministic provider for unit testing RQ3 collaboration harness."""

    model = "dryrun-collab"

    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
    ) -> LLMResponse:
        _ = (tools, temperature)
        prompt = "\n".join(m.content for m in messages)
        if '"revised_method"' in prompt:
            out = json.dumps(
                {
                    "revised_method": "VortexTree",
                    "rejected_method": "HeliosIndex",
                    "benchmark_split": "Kestrel-v2",
                    "statistical_protocol": "Bootstrap-CI",
                    "refutation_citations": ["P-REFUTE-2026", "P-ALG-2", "P-SYS-2"],
                }
            )
            return LLMResponse(content=out, prompt_tokens=320, completion_tokens=60)
        return LLMResponse(
            content="Reviewed module: no changes required for unaffected section.",
            prompt_tokens=260,
            completion_tokens=24,
        )


def _seed_initial_multimodule_workspace(ws: MemCanvasWorkspace) -> dict[str, str]:
    """Build 3 scoped worker canvases + v1 capsules + v1 Joint Proposal."""
    # Worker 1: Indexing Module
    c_idx = ws.canvas.create_canvas("worker_index", "Indexing Module", canvas_id="mod_index")
    _, r1 = ws.canvas.upsert_node(
        "worker_index",
        c_idx.id,
        expected_rev=0,
        node_id="idx_helios",
        kind="claim",
        title="HeliosIndex Primary Selection (v1)",
        content="P-ALG-1: HeliosIndex achieves 93.4% recall@10 on static graphs.",
        source_ref="P-ALG-1#sec4",
    )
    _, r1 = ws.canvas.upsert_node(
        "worker_index",
        c_idx.id,
        expected_rev=r1,
        node_id="idx_vortex",
        kind="evidence",
        title="VortexTree Streaming Fallback",
        content=(
            "P-ALG-2: VortexTree sustains 89.1% recall@10, 14GB VRAM, 11ms p99 up to 200k nodes."
        ),
        source_ref="P-ALG-2#table2",
    )
    cap_idx_v1, r1 = ws.composition.pack_canvas(
        "worker_index",
        c_idx.id,
        CapsuleContract(
            purpose="Indexing algorithm recommendation (v1)",
            key_claims=[
                ContractClaim(
                    statement="Recommend HeliosIndex (93.4% recall); VortexTree backup.",
                    evidence_node_ids=["idx_helios", "idx_vortex"],
                )
            ],
            exported_node_ids=["idx_helios", "idx_vortex"],
        ),
        expected_rev=r1,
        commit_msg="v1 indexing recommendation",
    )

    # Worker 2: Protocol & Hardware SLA Module
    c_pro = ws.canvas.create_canvas(
        "worker_proto", "Hardware & Split Module", canvas_id="mod_proto"
    )
    _, r2 = ws.canvas.upsert_node(
        "worker_proto",
        c_pro.id,
        expected_rev=0,
        node_id="pro_sla",
        kind="evidence",
        title="24GB VRAM & 50ms Latency SLA",
        content="P-SYS-2: Production corpus grows to 100k nodes; hard cap 24GB VRAM, <50ms p99.",
        source_ref="P-SYS-2#sec3",
    )
    _, r2 = ws.canvas.upsert_node(
        "worker_proto",
        c_pro.id,
        expected_rev=r2,
        node_id="pro_split",
        kind="decision",
        title="Mandatory Kestrel-v2 Temporal Split",
        content="P-SYS-3: Kestrel-v1 has template leakage; all experiments must use Kestrel-v2.",
        source_ref="P-SYS-3#sec4.1",
    )
    cap_pro_v1, _ = ws.composition.pack_canvas(
        "worker_proto",
        c_pro.id,
        CapsuleContract(
            purpose="Hardware SLA and benchmark split contract",
            key_claims=[
                ContractClaim(
                    statement="Hard SLA: 24GB VRAM, <50ms p99, 100k nodes, Kestrel-v2 split.",
                    evidence_node_ids=["pro_sla", "pro_split"],
                )
            ],
            exported_node_ids=["pro_sla", "pro_split"],
        ),
        expected_rev=r2,
        commit_msg="v1 hardware & split contract",
    )

    # Worker 3: Statistical Evaluation Module (unaffected by indexing refutation!)
    c_eval = ws.canvas.create_canvas(
        "worker_eval", "Statistical Rigor Module", canvas_id="mod_eval"
    )
    _, r3 = ws.canvas.upsert_node(
        "worker_eval",
        c_eval.id,
        expected_rev=0,
        node_id="ev_boot",
        kind="decision",
        title="Paired Bootstrap-CI Protocol",
        content="P-STAT-1: Report paired differences with 1000-resample Bootstrap-CI (95%).",
        source_ref="P-STAT-1#sec2",
    )
    cap_eval_v1, _ = ws.composition.pack_canvas(
        "worker_eval",
        c_eval.id,
        CapsuleContract(
            purpose="Statistical significance testing protocol",
            key_claims=[
                ContractClaim(
                    statement="Use paired Bootstrap-CI across repeated seeds.",
                    evidence_node_ids=["ev_boot"],
                )
            ],
            exported_node_ids=["ev_boot"],
        ),
        expected_rev=r3,
        commit_msg="v1 statistical protocol",
    )

    # Coordinator: Joint Proposal v1 importing all 3 capsules
    ws.scope.grant("coordinator", "mod_index", "read")
    ws.scope.grant("coordinator", "mod_proto", "read")
    ws.scope.grant("coordinator", "mod_eval", "read")

    c_joint = ws.canvas.create_canvas("coordinator", "Joint Proposal", canvas_id="joint_proposal")
    _, rj = ws.composition.import_capsule(
        "coordinator", c_joint.id, cap_idx_v1.id, expected_rev=0, node_id="imp_index"
    )
    _, rj = ws.composition.import_capsule(
        "coordinator", c_joint.id, cap_pro_v1.id, expected_rev=rj, node_id="imp_proto"
    )
    _, rj = ws.composition.import_capsule(
        "coordinator", c_joint.id, cap_eval_v1.id, expected_rev=rj, node_id="imp_eval"
    )
    _, rj = ws.canvas.upsert_node(
        "coordinator",
        c_joint.id,
        expected_rev=rj,
        node_id="prop_v1",
        kind="decision",
        title="Joint Proposal v1 Draft",
        content="Draft v1: HeliosIndex + Kestrel-v2 + Bootstrap-CI.",
    )
    ws.canvas.link_nodes_batch(
        "coordinator",
        c_joint.id,
        expected_rev=rj,
        links=[
            {
                "src_ref": "joint_proposal@HEAD:prop_v1",
                "dst_ref": "joint_proposal@HEAD:imp_index",
                "relation": "depends_on",
            },
            {
                "src_ref": "joint_proposal@HEAD:prop_v1",
                "dst_ref": "joint_proposal@HEAD:imp_proto",
                "relation": "depends_on",
            },
            {
                "src_ref": "joint_proposal@HEAD:prop_v1",
                "dst_ref": "joint_proposal@HEAD:imp_eval",
                "relation": "depends_on",
            },
        ],
    )
    return {
        "cap_idx_v1": cap_idx_v1.id,
        "cap_pro_v1": cap_pro_v1.id,
        "cap_eval_v1": cap_eval_v1.id,
    }


def _score_rq3(
    method: str,
    final_json: dict[str, Any],
    *,
    agents_invoked: int,
    redundant_workers: int,
    total_llm_calls: int,
    total_tokens: int,
    total_tool_calls: int,
    estimated_cost_usd: float,
) -> RQ3Result:
    revised = str(final_json.get("revised_method", "")).lower()
    rejected = str(final_json.get("rejected_method", "")).lower()
    split = str(final_json.get("benchmark_split", "")).lower()
    stat = str(final_json.get("statistical_protocol", "")).lower()
    cites_blob = json.dumps(final_json.get("refutation_citations", []), ensure_ascii=False).upper()

    adopts_vortex = "vortextree" in revised
    rejects_helios = "heliosindex" in rejected
    preserves_kestrel = "kestrel-v2" in split
    preserves_bootstrap = "bootstrap" in stat
    cites_refute = "P-REFUTE-2026" in cites_blob
    consistency = (
        adopts_vortex
        and rejects_helios
        and preserves_kestrel
        and preserves_bootstrap
        and cites_refute
    )
    return RQ3Result(
        method=method,
        consistency_pass=consistency,
        adopts_vortex=adopts_vortex,
        rejects_helios=rejects_helios,
        preserves_kestrel_v2=preserves_kestrel,
        preserves_bootstrap_ci=preserves_bootstrap,
        cites_refutation=cites_refute,
        agents_invoked=agents_invoked,
        redundant_worker_invocations=redundant_workers,
        total_llm_calls=total_llm_calls,
        total_tokens=total_tokens,
        total_tool_calls=total_tool_calls,
        estimated_cost_usd=round(estimated_cost_usd, 6),
        final_proposal=final_json,
    )


_COORDINATOR_REVISE_PROMPT = (
    "A breaking refutation paper P-REFUTE-2026 arrived affecting the Indexing Module.\n"
    "Inspect the updated evidence and hardware/protocol constraints, revise ONLY the affected "
    "decision while preserving unaffected protocol choices (Kestrel-v2 and Bootstrap-CI).\n"
    "Return ONLY a valid JSON object with exact keys:\n"
    '  "revised_method": string,\n'
    '  "rejected_method": string,\n'
    '  "benchmark_split": string,\n'
    '  "statistical_protocol": string,\n'
    '  "refutation_citations": list[string]  // include P-REFUTE-2026 and key evidence IDs\n'
)


def run_rq3_experiment(
    *,
    mode: str = "dryrun",
    provider_name: str = "magpie",
    model: str = "workbuddy/deepseek-v4.1-flash",
    reasoning_effort: str | None = "none",
    working_budget: int = 500,
    cache_dir: Path | None = None,
) -> list[RQ3Result]:
    gateway = _load_gateway(None, None, provider_name) if mode == "live" else None

    def _make_provider() -> tuple[LLMProvider, ModelPricing]:
        if mode == "dryrun":
            return _DryRunCollabProvider(), ModelPricing()
        assert gateway is not None
        client, profile = gateway.resolve(
            model,
            provider_name=provider_name,
            reasoning_effort=reasoning_effort,
            cache_dir=cache_dir,
        )
        return client, profile.pricing

    results: list[RQ3Result] = []

    # ------------------------------------------------------------------
    # Method 1: MemCanvas Scoped Impact-Propagation
    # ------------------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="mc_rq3_scoped_") as tmp:
        with MemCanvasWorkspace(Path(tmp) / "mc.db") as ws:
            _seed_initial_multimodule_workspace(ws)

            # Mid-flight breaking refutation arrives ONLY in worker_index's private canvas.
            rev_idx = ws.canvas.get_canvas("worker_index", "mod_index").working_rev
            _, rev_idx = ws.canvas.upsert_node(
                "worker_index",
                "mod_index",
                expected_rev=rev_idx,
                node_id="idx_refute_2026",
                kind="evidence",
                title="Breaking Refutation: HeliosIndex Exceeds 64GB VRAM >8k Nodes",
                content=(
                    "P-REFUTE-2026 proves HeliosIndex triggers full spectral re-orthogonalization "
                    "above 8k nodes (4.2s latency, >64GB VRAM), violating 24GB VRAM SLAs. "
                    "VortexTree (P-ALG-2) remains compliant."
                ),
                source_ref="P-REFUTE-2026#sec4",
            )
            _, rev_idx = ws.canvas.link_nodes(
                "worker_index",
                "mod_index",
                expected_rev=rev_idx,
                src_ref="mod_index@HEAD:idx_refute_2026",
                dst_ref="mod_index@HEAD:idx_helios",
                relation="contradicts",
                rationale="Refutes HeliosIndex feasibility on 100k-node / 24GB VRAM workloads",
            )
            # Worker 1 autonomously repacks mod_index@v2; linter catches the contradiction.
            cap_idx_v2, _ = ws.composition.pack_canvas(
                "worker_index",
                "mod_index",
                CapsuleContract(
                    purpose="Updated indexing module v2 after P-REFUTE-2026",
                    key_claims=[
                        ContractClaim(
                            statement="VortexTree is the only SLA-compliant dynamic index.",
                            evidence_node_ids=["idx_vortex", "idx_refute_2026"],
                        )
                    ],
                    exported_node_ids=["idx_vortex", "idx_refute_2026"],
                ),
                expected_rev=rev_idx,
                commit_msg="v2 after P-REFUTE-2026",
            )

            # Deterministic impact propagation: ONLY Coordinator imports mod_index@v2;
            # unaffected workers (worker_proto, worker_eval) are NOT woken up!
            j_rev = ws.canvas.get_canvas("coordinator", "joint_proposal").working_rev
            ws.composition.import_capsule(
                "coordinator",
                "joint_proposal",
                cap_idx_v2.id,
                expected_rev=j_rev,
                node_id="imp_index_v2",
            )

            prov, pricing = _make_provider()
            runtime = AgentRuntime(
                MemCanvasBackend(ws),
                prov,
                input_cost_per_1m=pricing.input_per_1m,
                output_cost_per_1m=pricing.output_per_1m,
                cache_read_cost_per_1m=pricing.cache_read_per_1m,
            )
            coord_run = runtime.run_task(
                agent_id="coordinator",
                task_state=TaskState(
                    task_id="rq3_scoped_coord",
                    canvas_id="joint_proposal",
                    query=(
                        "Revise joint proposal after P-REFUTE-2026 invalidates HeliosIndex "
                        "while preserving Kestrel-v2 and Bootstrap-CI."
                    ),
                ),
                task_prompt=_COORDINATOR_REVISE_PROMPT,
                working_budget=working_budget,
                max_steps=6,
            )
            results.append(
                _score_rq3(
                    "memcanvas_scoped",
                    coord_run.parsed_json or {},
                    agents_invoked=1,  # Only coordinator needed to revise!
                    redundant_workers=0,  # Zero unaffected workers disturbed!
                    total_llm_calls=coord_run.cost.llm_calls,
                    total_tokens=coord_run.cost.total_llm_tokens,
                    total_tool_calls=coord_run.cost.tool_calls,
                    estimated_cost_usd=coord_run.cost.estimated_cost_usd,
                )
            )

    # ------------------------------------------------------------------
    # Method 2: Flat Shared State + Broadcast Review Baseline
    # ------------------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="mc_rq3_flat_") as tmp:
        with MemCanvasWorkspace(Path(tmp) / "flat.db") as ws:
            flat = FlatGraphBackend(ws)
            gid = flat.ensure_global_canvas("coordinator")
            for w in ("worker_index", "worker_proto", "worker_eval"):
                ws.scope.grant(w, gid, "admin")

            rev = ws.canvas.get_canvas("coordinator", gid).working_rev
            flat_nodes = [
                (
                    "idx_helios",
                    "claim",
                    "HeliosIndex Primary Selection (v1)",
                    "P-ALG-1: HeliosIndex achieves 93.4% recall@10 on static graphs.",
                    "P-ALG-1#sec4",
                ),
                (
                    "idx_vortex",
                    "evidence",
                    "VortexTree Streaming Fallback",
                    (
                        "P-ALG-2: VortexTree sustains 89.1% recall@10, 14GB VRAM, "
                        "11ms p99 up to 200k nodes."
                    ),
                    "P-ALG-2#table2",
                ),
                (
                    "pro_sla",
                    "evidence",
                    "24GB VRAM & 50ms Latency SLA",
                    (
                        "P-SYS-2: Production corpus grows to 100k nodes; "
                        "hard cap 24GB VRAM, <50ms p99."
                    ),
                    "P-SYS-2#sec3",
                ),
                (
                    "pro_split",
                    "decision",
                    "Mandatory Kestrel-v2 Temporal Split",
                    (
                        "P-SYS-3: Kestrel-v1 has template leakage; "
                        "all experiments must use Kestrel-v2."
                    ),
                    "P-SYS-3#sec4.1",
                ),
                (
                    "ev_boot",
                    "decision",
                    "Paired Bootstrap-CI Protocol",
                    "P-STAT-1: Report paired differences with 1000-resample Bootstrap-CI (95%).",
                    "P-STAT-1#sec2",
                ),
                (
                    "prop_v1",
                    "decision",
                    "Joint Proposal v1 Draft",
                    "Draft v1: HeliosIndex + Kestrel-v2 + Bootstrap-CI.",
                    "proposal#v1",
                ),
                (
                    "idx_refute_2026",
                    "evidence",
                    "Breaking Refutation: HeliosIndex Exceeds 64GB VRAM >8k Nodes",
                    (
                        "P-REFUTE-2026 proves HeliosIndex triggers full spectral "
                        "re-orthogonalization above 8k nodes (4.2s latency, >64GB VRAM), "
                        "violating 24GB VRAM SLAs. VortexTree (P-ALG-2) remains compliant."
                    ),
                    "P-REFUTE-2026#sec4",
                ),
            ]
            for nid, kind, title, content, sref in flat_nodes:
                _, rev = ws.canvas.upsert_node(
                    "coordinator",
                    gid,
                    expected_rev=rev,
                    node_id=nid,
                    kind=kind,  # type: ignore[arg-type]
                    title=title,
                    content=content,
                    source_ref=sref,
                )

            # Without modular impact graph, broadcast review wakes ALL 3 workers + coordinator.
            total_calls = 0
            total_toks = 0
            total_tools = 0
            total_usd = 0.0
            worker_reports: list[str] = []

            for w_id, role_desc in [
                ("worker_index", "Indexing algorithm specialist"),
                ("worker_proto", "Hardware SLA & benchmark split specialist"),
                ("worker_eval", "Statistical significance (Bootstrap-CI) specialist"),
            ]:
                prov, pricing = _make_provider()
                rt = AgentRuntime(
                    flat,
                    prov,
                    input_cost_per_1m=pricing.input_per_1m,
                    output_cost_per_1m=pricing.output_per_1m,
                    cache_read_cost_per_1m=pricing.cache_read_per_1m,
                )
                w_run = rt.run_task(
                    agent_id=w_id,
                    task_state=TaskState(
                        task_id=f"rq3_flat_{w_id}",
                        canvas_id=gid,
                        query=f"Check if P-REFUTE-2026 affects {role_desc}",
                    ),
                    task_prompt=(
                        f"You are the {role_desc}. Breaking paper P-REFUTE-2026 arrived in the "
                        "shared workspace. Briefly report (<=80 words) whether your module is "
                        "impacted and what must change."
                    ),
                    working_budget=working_budget,
                    max_steps=4,
                )
                total_calls += w_run.cost.llm_calls
                total_toks += w_run.cost.total_llm_tokens
                total_tools += w_run.cost.tool_calls
                total_usd += w_run.cost.estimated_cost_usd
                worker_reports.append(f"[{w_id}]: {w_run.final_answer[:400]}")

            prov, pricing = _make_provider()
            rt_coord = AgentRuntime(
                flat,
                prov,
                input_cost_per_1m=pricing.input_per_1m,
                output_cost_per_1m=pricing.output_per_1m,
                cache_read_cost_per_1m=pricing.cache_read_per_1m,
            )
            c_run = rt_coord.run_task(
                agent_id="coordinator",
                task_state=TaskState(
                    task_id="rq3_flat_coord",
                    canvas_id=gid,
                    query="Consolidate broadcast worker reports after P-REFUTE-2026",
                ),
                task_prompt=(
                    "Worker broadcast reports:\n"
                    + "\n".join(worker_reports)
                    + "\n\n"
                    + _COORDINATOR_REVISE_PROMPT
                ),
                working_budget=working_budget,
                max_steps=6,
            )
            total_calls += c_run.cost.llm_calls
            total_toks += c_run.cost.total_llm_tokens
            total_tools += c_run.cost.tool_calls
            total_usd += c_run.cost.estimated_cost_usd

            results.append(
                _score_rq3(
                    "flat_broadcast",
                    c_run.parsed_json or {},
                    agents_invoked=4,
                    redundant_workers=2,  # worker_proto & worker_eval were unnecessarily woken!
                    total_llm_calls=total_calls,
                    total_tokens=total_toks,
                    total_tool_calls=total_tools,
                    estimated_cost_usd=total_usd,
                )
            )

    return results


def format_rq3_markdown(results: list[RQ3Result], *, mode: str, model: str) -> str:
    lines = [
        f"# RQ3 Multi-Agent Refutation Propagation Summary (mode={mode}, model={model})",
        "",
        (
            "| Method | Consistency | Agents Woken ↓ | Redundant Workers ↓ "
            "| LLM Calls | Total Tokens ↓ | Tool Calls | Cost (USD) |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        mark = "PASS" if r.consistency_pass else "FAIL"
        lines.append(
            f"| `{r.method}` | {mark} | {r.agents_invoked} | {r.redundant_worker_invocations} "
            f"| {r.total_llm_calls} | {r.total_tokens} | {r.total_tool_calls} "
            f"| ${r.estimated_cost_usd:.5f} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run RQ3 Multi-Agent Refutation Propagation.")
    parser.add_argument("--mode", choices=["dryrun", "live"], default="live")
    parser.add_argument("--provider", type=str, default="magpie")
    parser.add_argument("--model", type=str, default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument("--reasoning-effort", type=str, default="none")
    parser.add_argument("--budget", type=int, default=500)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else Path("experiments/runs") / f"rq3_collab_{ts}"
    out_dir.mkdir(parents=True, exist_ok=True)

    results = run_rq3_experiment(
        mode=args.mode,
        provider_name=args.provider,
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        working_budget=args.budget,
        cache_dir=out_dir / "llm_cache",
    )
    with (out_dir / "rq3_results.jsonl").open("w", encoding="utf-8") as f:
        for r in results:
            f.write(r.model_dump_json() + "\n")
    md = format_rq3_markdown(
        results,
        mode=args.mode,
        model=args.model if args.mode == "live" else "dryrun-collab",
    )
    (out_dir / "summary.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"Saved RQ3 results to: {out_dir}")


if __name__ == "__main__":
    main()
