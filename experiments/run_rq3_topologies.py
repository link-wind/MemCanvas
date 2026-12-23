"""Compare scoped capsule invalidation and flat broadcast across twelve refutation DAGs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import networkx as nx
from memcanvas import CapsuleContract, ContractClaim, MemCanvasWorkspace
from memcanvas_eval.backends import MemCanvasBackend
from memcanvas.domain.models import Capsule
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime import (
    AgentRunResult,
    ChatMessage,
    LLMProvider,
    LLMResponse,
    ModelPricing,
    TaskState,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from memcanvas_eval.backends import FlatGraphBackend

from experiments.autonomous_authoring import runtime
from experiments.probe_budget import (
    MAX_PROBE_USD,
    MAX_SWEEP_USD,
    MeteredProbeProvider,
    ProbeBudget,
)
from experiments.run_autonomous import PILOT_MODELS, ReadOnlyMemory, reasoning_effort, write_json
from experiments.run_eval import _load_gateway

METHODS = ("memcanvas_scoped", "flat_broadcast")
_PUBLISHER = "fixture_publisher"


@dataclass(frozen=True)
class Wave:
    sources: tuple[str, ...]
    expected_order: tuple[str, ...]
    version: int = 2
    draft: bool = False


@dataclass(frozen=True)
class Topology:
    name: str
    # Edges point from the published module to its importer.
    edges: tuple[tuple[str, str], ...]
    waves: tuple[Wave, ...]
    isolated: tuple[str, ...] = ()
    pins: dict[tuple[str, str], int] = field(default_factory=dict)

    def graph(self) -> nx.DiGraph:
        graph = nx.DiGraph(self.edges)
        graph.add_nodes_from(self.isolated)
        return graph


_DIAMOND = (("A", "B"), ("A", "C"), ("B", "D"), ("C", "D"))
_VERSION_BRANCHES = (("A", "B"), ("A", "C"), ("B", "B2"), ("C", "C2"))

TOPOLOGIES = (
    Topology(
        "leaf_refutation_star",
        (("A", "R"), ("B", "R"), ("C", "R")),
        (Wave(("A",), ("R",)),),
    ),
    Topology(
        "leaf_refutation_deep_chain",
        (("A", "B"), ("B", "C"), ("C", "D"), ("E", "D")),
        (Wave(("A",), ("B", "C", "D")),),
    ),
    Topology(
        "mid_dag_cascade",
        (("L1", "M"), ("L2", "M"), ("M", "R1"), ("M", "R2")),
        (Wave(("M",), ("R1", "R2")),),
        isolated=("U",),
    ),
    Topology("diamond_convergence", _DIAMOND, (Wave(("A",), ("B", "C", "D")),), ("U",)),
    Topology(
        "double_diamond_cascade",
        (*_DIAMOND, ("D", "E"), ("D", "F"), ("E", "G"), ("F", "G"), ("S", "G")),
        (Wave(("A",), ("B", "C", "D", "E", "F", "G")),),
    ),
    Topology(
        "multi_version_v1_v2_v3_upgrade",
        _VERSION_BRANCHES,
        (Wave(("A",), ("B", "B2")), Wave(("A",), ("B", "B2", "C", "C2"), version=3)),
        pins={("A", "C"): 2},
    ),
    Topology(
        "wide_fanout_selective",
        tuple((f"W{i:02d}", f"R{(i - 1) // 5 + 1}") for i in range(1, 11)),
        (Wave(("W03",), ("R1",)),),
    ),
    Topology(
        "dual_source_refutation",
        (
            ("A", "A1"),
            ("B", "B1"),
            ("A1", "R"),
            ("B1", "R"),
            ("U1", "R"),
            ("U2", "R"),
            ("U3", "R"),
        ),
        (Wave(("A", "B"), ("A1", "B1", "R")),),
    ),
    Topology(
        "partial_repack_upgrade",
        (("L", "M"), ("L", "S"), ("M", "R"), ("S", "R"), ("R", "Z")),
        (Wave(("M",), ("R", "Z")),),
    ),
    Topology(
        "irrelevant_isolated_update",
        (("A", "B"), ("B", "R")),
        (Wave(("X",), ()),),
        isolated=("X",),
    ),
    Topology(
        "irrelevant_draft_unpacked",
        (("A", "R"), ("B", "R")),
        (Wave(("X",), (), draft=True),),
        isolated=("X",),
    ),
    Topology(
        "version_already_current_noop",
        (("A", "B"), ("A", "C"), ("B", "R"), ("C", "R")),
        (Wave(("A",), ()),),
        pins={("A", "B"): 2, ("A", "C"): 2},
    ),
)

Findings = dict[str, dict[str, Any]]


def _finding(module: str, version: int) -> dict[str, Any]:
    return {
        "revision": version,
        "recommendation": f"{module}-{('Atlas', 'Boreal', 'Cirrus')[version - 1]}",
        "citation": f"P-{module}-{version}#trial",
    }


def _merge(*reports: Findings) -> Findings:
    merged: Findings = {}
    for report in reports:
        for module, row in report.items():
            if module not in merged or row["revision"] > merged[module]["revision"]:
                merged[module] = row
    return merged


def _record(module: str, findings: Findings) -> str:
    return "Review record: " + json.dumps({"module": module, "findings": findings}, sort_keys=True)


class _DryRunReviewer:
    """Read the same named inputs requested of the live reviewer through native tools."""

    def __init__(self, model: str) -> None:
        self.model = model

    def generate(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
    ) -> LLMResponse:
        _ = temperature
        prompt = next(m.content for m in messages if m.role == "user")
        module = re.search(r"^Review module (\w+)", prompt)[1]
        node_ids = re.search(r"^Input records: (.+)$", prompt, re.MULTILINE)[1].split(", ")
        inputs = [m for m in messages if m.role == "tool"]
        calls = []
        content = ""
        if not inputs and any(t.name == "inspect" for t in tools):
            canvas_id = re.search(r"# Canvas: .* \((\w+) @rev=", messages[1].content)[1]
            calls = [
                ToolCall(
                    id=f"read_{node_id}",
                    name="inspect",
                    arguments={"node_ref": f"{canvas_id}@HEAD:{node_id}"},
                )
                for node_id in node_ids
            ]
        else:
            reports = []
            for message in inputs:
                node = json.loads(message.content).get("data", {}).get("node", {})
                _, marker, body = node.get("content", "").partition("Review record: ")
                if marker:
                    reports.append(json.JSONDecoder().raw_decode(body)[0]["findings"])
            content = json.dumps({"module": module, "findings": _merge(*reports)}, sort_keys=True)
        return LLMResponse(
            content=content,
            tool_calls=calls,
            prompt_tokens=estimate_tokens(
                json.dumps([m.model_dump(exclude_none=True) for m in messages])
                + json.dumps([tool.model_dump() for tool in tools])
            ),
            completion_tokens=estimate_tokens(
                content or json.dumps([call.model_dump() for call in calls])
            ),
        )


class _Scenario:
    def __init__(self, ws: MemCanvasWorkspace, topology: Topology, method: str) -> None:
        self.ws = ws
        self.graph = topology.graph()
        self.order = list(nx.lexicographical_topological_sort(self.graph))
        self.scoped = method == "memcanvas_scoped"
        self.flat = FlatGraphBackend(ws, name=method)
        backend = MemCanvasBackend(ws, name=method) if self.scoped else self.flat
        self.backend = _ReviewMemory(backend)
        self.capsules: dict[str, Capsule] = {}
        self.reports: dict[str, Findings] = {}
        self.versions: dict[str, int] = {}
        self.import_versions: dict[tuple[str, str], int] = {}

        if not self.scoped:
            self.flat.ensure_global_canvas(_PUBLISHER)
        # Seed pre-pinned consumers from the actual v2 publication while others still use v1.
        for module in self.order:
            if self.scoped:
                ws.canvas.create_canvas(_PUBLISHER, f"Module {module}", canvas_id=module)
                ws.scope.grant(module, module, "read")
            self.write_finding(module, 1)
            initial = self.compose_initial(module, topology)
            self.publish(module, initial)
            pre_published = max(
                (topology.pins.get((module, child), 1) for child in self.graph.successors(module)),
                default=1,
            )
            if pre_published > 1:
                self.publish_revision(module, pre_published)
        if not self.scoped:
            canvas = self.flat.global_canvas_id
            ws.canvas.link_nodes_batch(
                _PUBLISHER,
                canvas,
                expected_rev=self.revision(_PUBLISHER),
                links=[
                    dict(
                        src_ref=f"{canvas}@HEAD:report_{target}",
                        dst_ref=f"{canvas}@HEAD:report_{source}",
                        relation="depends_on",
                    )
                    for source, target in self.graph.edges
                ],
            )

    def canvas_id(self, module: str) -> str:
        return module if self.scoped else self.flat.global_canvas_id

    def revision(self, module: str) -> int:
        return self.ws.canvas.get_canvas(_PUBLISHER, self.canvas_id(module)).working_rev

    def write_finding(self, module: str, version: int, *, draft: bool = False) -> None:
        canvas = self.canvas_id(module)
        finding = _finding(module, version)
        previous = self.versions.get(module)
        if previous is not None and not draft:
            old = _finding(module, previous)
            self.ws.canvas.upsert_node(
                _PUBLISHER,
                canvas,
                expected_rev=self.revision(module),
                node_id=f"prior_{module}_{previous}",
                kind="evidence",
                title=f"Previous trial {module} revision {previous}",
                content=_record(module, {module: old}),
                source_ref=old["citation"],
            )
        node_id = f"draft_{module}" if draft else f"finding_{module}"
        _, revision = self.ws.canvas.upsert_node(
            _PUBLISHER,
            canvas,
            expected_rev=self.revision(module),
            node_id=node_id,
            kind="evidence",
            title=f"Trial bulletin {module} revision {version}",
            content=_record(module, {module: finding}),
            source_ref=finding["citation"],
        )
        if previous is not None and not draft:
            self.ws.canvas.link_nodes(
                _PUBLISHER,
                canvas,
                expected_rev=revision,
                src_ref=f"{canvas}@HEAD:{node_id}",
                dst_ref=f"{canvas}@HEAD:prior_{module}_{previous}",
                relation="contradicts",
                rationale="The new trial invalidates the previous choice.",
            )
        if not draft:
            self.versions[module] = version

    def import_report(self, module: str, source: str, capsule: Capsule) -> None:
        key = (source, module)
        previous = self.import_versions.get(key)
        if previous == capsule.source_version:
            return
        node_id = f"report_{source}"
        with self.ws.store.transaction():
            revision = self.revision(module)
            if previous is not None:
                revision = self.ws.store.delete_working_node(module, node_id, revision)
            self.ws.composition.import_capsule(
                _PUBLISHER,
                module,
                capsule.id,
                expected_rev=revision,
                node_id=node_id,
            )
        self.import_versions[key] = capsule.source_version

    def compose_initial(self, module: str, topology: Topology) -> Findings:
        inputs = [{module: _finding(module, 1)}]
        for parent in self.graph.predecessors(module):
            version = topology.pins.get((parent, module), 1)
            if self.scoped:
                self.import_report(
                    module, parent, self.ws.store.get_capsule(f"cap_{parent}_{version}")
                )
            inputs.append({**self.reports[parent], parent: _finding(parent, version)})
        return _merge(*inputs)

    def publish(self, module: str, findings: Findings) -> None:
        self.reports[module] = findings
        # The scoped workspace uses the imported node with this name in each consumer.
        report = _record(module, findings)
        node_id = f"own_report_{module}" if self.scoped else f"report_{module}"
        _, revision = self.ws.canvas.upsert_node(
            _PUBLISHER,
            self.canvas_id(module),
            expected_rev=self.revision(module),
            node_id=node_id,
            kind="decision",
            title=f"Published report {module}",
            content=report,
        )
        if not self.scoped:
            return
        version = self.ws.canvas.get_canvas(_PUBLISHER, module).latest_version + 1
        cap, _ = self.ws.composition.pack_canvas(
            _PUBLISHER,
            module,
            CapsuleContract(
                purpose=f"Published report {module}",
                key_claims=[ContractClaim(statement=report, evidence_node_ids=[node_id])],
                exported_node_ids=[node_id],
            ),
            expected_rev=revision,
            capsule_id=f"cap_{module}_{version}",
        )
        self.capsules[module] = cap

    def publish_revision(self, module: str, version: int) -> None:
        self.write_finding(module, version)
        self.publish(module, {**self.reports[module], module: _finding(module, version)})

    def wake_order(self, wave: Wave) -> list[str]:
        if not self.scoped:
            return [module for module in self.order if module not in wave.sources]
        traces = [
            self.ws.composition.trace_impact(
                source,
                only_stale_against_version=None if wave.draft else wave.version,
            )
            for source in wave.sources
        ]
        if len(traces) == 1:
            return traces[0]
        affected = set().union(*map(set, traces)) - set(wave.sources)
        active = nx.DiGraph()
        active.add_nodes_from(affected)
        active.add_edges_from(
            (source, target)
            for target, source, _ in self.ws.store.list_import_edges()
            if source in affected and target in affected
        )
        return list(nx.lexicographical_topological_sort(active))

    def review(
        self, module: str, provider: LLMProvider, pricing: ModelPricing, *, working_budget: int
    ) -> AgentRunResult:
        parents = sorted(self.graph.predecessors(module))
        if self.scoped:
            for parent in parents:
                self.import_report(module, parent, self.capsules[parent])
        ids = [f"finding_{module}", *(f"report_{parent}" for parent in parents)]
        prompt = (
            f"Review module {module} after a research bulletin update.\n"
            f"Input records: {', '.join(ids)}\n"
            "Use the named local trial bulletin and the published reports of the named direct "
            "prerequisites. Inspect records when needed. Merge their findings, keeping the "
            "highest revision for each module and retaining its recommendation and citation. "
            'Return only JSON with keys "module" (reviewed module ID) and "findings" '
            '(object keyed by module ID with "revision" integer, "recommendation" string, '
            'and "citation" string).'
        )
        result = runtime(self.backend, provider, pricing).run_task(
            agent_id=module,
            task_state=TaskState(
                task_id=f"review_{module}",
                canvas_id=self.canvas_id(module),
                query=" ".join(ids),
            ),
            task_prompt=prompt,
            working_budget=working_budget,
            max_steps=6,
        )
        parsed = result.parsed_json or {}
        findings = parsed.get("findings")
        if parsed.get("module") != module or not isinstance(findings, dict):
            findings = {}
        self.publish(module, findings)
        return result


class _ReviewMemory(ReadOnlyMemory):
    """Expose the same record lookup tool in both arms."""

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="inspect",
                description="Read a working-memory record using canvas_id@HEAD:node_id.",
                parameters_schema={
                    "type": "object",
                    "properties": {"node_ref": {"type": "string"}},
                    "required": ["node_ref"],
                },
            )
        ]

    def execute_tool(self, agent_id: str, tool_name: str, args: dict[str, Any]) -> ToolResult:
        if tool_name != "inspect":
            return ToolResult(ok=False, error={"message": "Review tools only allow record lookup."})
        result = self.backend.execute_tool(
            agent_id, tool_name, {"node_ref": args.get("node_ref", "")}
        )
        if not result.ok or "node" not in result.data:
            return result.model_copy(update={"trace_id": None})
        node = result.data["node"]
        return ToolResult(ok=True, data={"node": {"id": node["id"], "content": node["content"]}})


def _scope[T: (str, tuple[int, str])](expected: set[T], actual: set[T]) -> dict[str, Any]:
    matched = len(expected & actual)
    return {
        "expected_wake_set": sorted(expected),
        "actual_wake_set": sorted(actual),
        "exact_scope_match": actual == expected,
        "wake_precision": matched / len(actual) if actual else float(not expected),
        "wake_recall": matched / len(expected) if expected else 1.0,
        "redundant_worker_invocations": len(actual - expected),
    }


def run_topology(
    topology: Topology,
    method: str,
    *,
    model: str = "diagnostic-offline-policy",
    provider: LLMProvider | None = None,
    pricing: ModelPricing | None = None,
    working_budget: int = 500,
) -> dict[str, Any]:
    """Execute one arm in a fresh workspace. Omitting the provider selects offline mode."""
    if method not in METHODS:
        raise ValueError(f"Unknown method: {method}")
    provider = provider if provider is not None else _DryRunReviewer(model)
    pricing = pricing if pricing is not None else ModelPricing()
    waves = []
    costs = []
    with MemCanvasWorkspace() as ws:
        state = _Scenario(ws, topology, method)
        for wave in topology.waves:
            for source in wave.sources:
                if wave.draft:
                    state.write_finding(source, wave.version, draft=True)
                elif state.versions[source] < wave.version:
                    state.publish_revision(source, wave.version)
            order = state.wake_order(wave)
            imports_before = sorted(ws.store.list_import_edges()) if state.scoped else []
            for module in order:
                costs.append(
                    state.review(module, provider, pricing, working_budget=working_budget).cost
                )

            # Every report must preserve the current findings of all its ancestors.
            consistent = all(
                _record(module, state.reports[module])
                == _record(
                    module,
                    {
                        parent: _finding(parent, state.versions[parent])
                        for parent in nx.ancestors(state.graph, module) | {module}
                    },
                )
                for module in state.order
            )
            waves.append(
                {
                    "sources": list(wave.sources),
                    "published_version": None if wave.draft else wave.version,
                    "expected_order": list(wave.expected_order),
                    "actual_order": order,
                    "imports_before": imports_before,
                    "imports_after": sorted(ws.store.list_import_edges()) if state.scoped else [],
                    **_scope(set(wave.expected_order), set(order)),
                    "consistency_pass": consistent,
                }
            )
    return {
        "model": model,
        "topology": topology.name,
        "method": method,
        **_aggregate_wakes(waves),
        "consistency_pass": all(wave["consistency_pass"] for wave in waves),
        "total_llm_calls": sum(cost.llm_calls for cost in costs),
        "total_tokens": sum(cost.total_llm_tokens for cost in costs),
        "total_tool_calls": sum(cost.tool_calls for cost in costs),
        "estimated_cost_usd": sum(cost.estimated_cost_usd for cost in costs),
        "waves": waves,
    }


def _aggregate_wakes(waves: list[dict[str, Any]]) -> dict[str, Any]:
    expected = {module for wave in waves for module in wave["expected_wake_set"]}
    actual = {module for wave in waves for module in wave["actual_wake_set"]}
    # Count worker-invocations per wave. A union would hide redundant wakes in earlier waves.
    metrics = _scope(
        {
            (index, module)
            for index, wave in enumerate(waves)
            for module in wave["expected_wake_set"]
        },
        {(index, module) for index, wave in enumerate(waves) for module in wave["actual_wake_set"]},
    )
    return {
        **metrics,
        "expected_wake_set": sorted(expected),
        "actual_wake_set": sorted(actual),
        "exact_wave_scope_match": metrics["exact_scope_match"],
        "exact_scope_match": actual == expected,
    }


def _report(output: Path, rows: list[dict[str, Any]], mode: str, spend: list, error: str) -> None:
    aggregate = {}
    lines = [
        f"# RQ3 · 12 个 DAG 拓扑 · {mode}",
        "",
        "范围完全匹配要求每一波的唤醒集合分别匹配。精确率、召回率和冗余次数按代理调用统计。",
        "",
        "| 模型 | 方法 | 拓扑 | 范围完全匹配 | 精确率 | 召回率 | 冗余 | 一致 | LLM 调用 "
        "| Token | 工具调用 | 估算 USD |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model in dict.fromkeys(row["model"] for row in rows):
        aggregate[model] = {}
        for method in METHODS:
            group = [r for r in rows if r["model"] == model and r["method"] == method]
            if not group:
                continue
            waves = [
                {
                    key: [f"{row['topology']}/{node}" for node in wave[key]]
                    for key in ("expected_wake_set", "actual_wake_set")
                }
                for row in group
                for wave in row["waves"]
            ]
            summary = {
                **_aggregate_wakes(waves),
                "topologies": len(group),
                "exact_scope_matches": sum(row["exact_scope_match"] for row in group),
                "exact_wave_scope_matches": sum(row["exact_wave_scope_match"] for row in group),
                "consistency_passes": sum(row["consistency_pass"] for row in group),
                **{
                    key: sum(row[key] for row in group)
                    for key in (
                        "total_llm_calls",
                        "total_tokens",
                        "total_tool_calls",
                        "estimated_cost_usd",
                    )
                },
            }
            aggregate[model][method] = summary
            lines.append(
                f"| {model} | {method} | {len(group)} | {summary['exact_wave_scope_matches']} "
                f"| {summary['wake_precision']:.1%} | {summary['wake_recall']:.1%} "
                f"| {summary['redundant_worker_invocations']} | {summary['consistency_passes']} "
                f"| {summary['total_llm_calls']} | {summary['total_tokens']} "
                f"| {summary['total_tool_calls']} | ${summary['estimated_cost_usd']:.5f} |"
            )
    if error:
        lines.extend(["", f"运行中止。{error}"])
    write_json(output / "results.json", {"rows": rows, "aggregate": aggregate, "error": error})
    write_json(output / "spend.json", spend)
    (output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("dryrun", "live"), default="dryrun")
    parser.add_argument("--models", nargs="+", default=PILOT_MODELS)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget-db", type=Path)
    parser.add_argument("--allow-sweep-budget", action="store_true")
    parser.add_argument("--budget-usd", type=float, default=0.49)
    parser.add_argument("--budget-max-calls", type=int, default=10_000)
    parser.add_argument("--providers-toml")
    parser.add_argument("--working-budget", type=int, default=500)
    args = parser.parse_args(argv)
    if args.working_budget < 1:
        parser.error("--working-budget must be positive")
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    budget = None
    gateway = None
    rows = []
    error = ""
    try:
        if args.mode == "live":
            path = args.budget_db or output / "api_budget.db"
            path.parent.mkdir(parents=True, exist_ok=True)
            budget = ProbeBudget(
                path, args.budget_usd, max_calls=args.budget_max_calls,
                max_limit_usd=MAX_SWEEP_USD if args.allow_sweep_budget else MAX_PROBE_USD,
            )
            gateway = _load_gateway(args.providers_toml, None, "magpie")
        for model in dict.fromkeys(args.models):
            key = hashlib.sha256(model.encode()).hexdigest()[:16]
            root = output / "checkpoints" / f"rq3-v1-{args.mode}-{args.working_budget}" / key
            provider = None
            pricing = None
            for topology in TOPOLOGIES:
                for method in METHODS:
                    checkpoint = root / topology.name / f"{method}.json"
                    if checkpoint.exists():
                        row = json.loads(checkpoint.read_text(encoding="utf-8"))
                    else:
                        if gateway is not None and provider is None:
                            assert budget is not None
                            client, profile = gateway.resolve(
                                model,
                                provider_name="magpie",
                                reasoning_effort=reasoning_effort(model),
                                cache_dir=output / "llm_cache",
                            )
                            if profile.model_id != model or not profile.supports_tools:
                                raise ValueError(f"Expected native tool-calling model {model}.")
                            pricing = profile.pricing
                            provider = MeteredProbeProvider(
                                client,
                                pricing,
                                budget,
                                retry_reasoning="deepseek" not in model.casefold(),
                            )
                        row = run_topology(
                            topology,
                            method,
                            model=model,
                            provider=provider,
                            pricing=pricing,
                            working_budget=args.working_budget,
                        )
                        write_json(checkpoint, row)
                    rows.append(row)
                    print(f"{model} {topology.name} {method}: {row['actual_wake_set']}", flush=True)
    except (RuntimeError, ValueError, KeyError) as exc:
        error = str(exc)
        print(error, file=sys.stderr)
    finally:
        _report(output, rows, args.mode, budget.totals() if budget else [], error)
    if error:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
