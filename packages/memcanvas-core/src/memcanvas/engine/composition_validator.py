"""Three-tier cross-capsule Composition Validator (L1 structural, L2 constraints, opt-in L3)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from memcanvas.domain.models import Capsule, CompositionFinding, Node
from memcanvas.storage.sqlite_store import SQLiteStore

if TYPE_CHECKING:
    from memcanvas.runtime.gateway import ProviderGateway

SemanticReviewCallable = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]

_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")


def _norm_key(domain: str | None, key: str | None) -> tuple[str, str] | None:
    d = (domain or "").strip().lower()
    k = (key or "").strip().lower()
    if not k:
        return None
    return (d or "general", k)


def _norm_val(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().lower().split())
    return cleaned or None


class CompositionValidator:
    """Validates co-mounted Capsules on a Canvas across L1, L2, and opt-in L3 tiers."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def validate_canvas(
        self,
        canvas_id: str,
        *,
        enable_semantic_review: bool = False,
        gateway: ProviderGateway | None = None,
        model: str = "deepseek-v3.2",
        provider_name: str | None = None,
        timeout_seconds: float = 15.0,
        semantic_reviewer: SemanticReviewCallable | None = None,
    ) -> list[CompositionFinding]:
        """Run L1 + L2 deterministic checks and optional L3 narrow semantic conflict review."""
        mounted = self._list_mounted_capsules(canvas_id)
        if not mounted:
            return []

        findings: list[CompositionFinding] = []
        findings.extend(self._run_l1_structural(mounted))
        findings.extend(self._run_l2_deterministic(mounted))

        if enable_semantic_review and len(mounted) >= 2:
            findings.extend(
                self._run_l3_semantic(
                    mounted,
                    gateway=gateway,
                    model=model,
                    provider_name=provider_name,
                    timeout_seconds=timeout_seconds,
                    semantic_reviewer=semantic_reviewer,
                )
            )
        return findings

    def _list_mounted_capsules(self, canvas_id: str) -> list[tuple[Node, Capsule]]:
        """Return active mounted (working_node, Capsule) pairs on ``canvas_id``."""
        working_nodes = {
            n.id: n
            for n in self._store.list_working_nodes(canvas_id)
            if n.status == "active" and n.kind == "capsule"
        }
        mounted: list[tuple[Node, Capsule]] = []
        seen_node_ids: set[str] = set()
        for imp in self._store.list_canvas_imports(canvas_id):
            node = working_nodes.get(imp.target_node_id)
            if node is None or node.id in seen_node_ids:
                continue
            try:
                cap = self._store.get_capsule(imp.capsule_id)
            except Exception:
                continue
            mounted.append((node, cap))
            seen_node_ids.add(node.id)
        return mounted

    def _collect_transitive_versions(
        self,
        root_capsule: Capsule,
        root_node_id: str,
    ) -> dict[str, set[tuple[int, str, str]]]:
        """Map source_canvas_id -> {(version, via_capsule_id, via_node_id)} transitively."""
        # Include the mounted capsule itself and every nested dependency it pulls in.
        result: dict[str, set[tuple[int, str, str]]] = defaultdict(set)
        result[root_capsule.source_canvas_id].add(
            (root_capsule.source_version, root_capsule.id, root_node_id)
        )
        visited: set[str] = set()

        def _walk(cap: Capsule) -> None:
            if cap.id in visited:
                return
            visited.add(cap.id)

            # 1. Explicit/auto-recorded dependencies on contract
            for dep in cap.contract.dependencies:
                result[dep.source_canvas_id].add(
                    (dep.source_version, root_capsule.id, root_node_id)
                )
                try:
                    dep_cap = self._store.get_capsule(dep.capsule_id)
                except Exception:
                    continue
                _walk(dep_cap)

            # 2. Nested capsule nodes frozen inside this capsule's snapshot
            try:
                snap = self._store.get_snapshot(cap.source_canvas_id, cap.source_version)
            except Exception:
                return
            for node in snap.nodes:
                if node.status == "archived" or node.kind != "capsule":
                    continue
                nested_id = node.metadata.get("capsule_id")
                if not isinstance(nested_id, str):
                    continue
                try:
                    nested_cap = self._store.get_capsule(nested_id)
                except Exception:
                    continue
                result[nested_cap.source_canvas_id].add(
                    (nested_cap.source_version, root_capsule.id, root_node_id)
                )
                _walk(nested_cap)

        _walk(root_capsule)
        return result

    def _run_l1_structural(
        self,
        mounted: list[tuple[Node, Capsule]],
    ) -> list[CompositionFinding]:
        findings: list[CompositionFinding] = []
        # source_canvas_id -> version -> set[(root_capsule_id, root_node_id)]
        by_source: dict[str, dict[int, set[tuple[str, str]]]] = defaultdict(
            lambda: defaultdict(set)
        )
        for node, cap in mounted:
            transitive = self._collect_transitive_versions(cap, node.id)
            for src_cid, entries in transitive.items():
                for ver, root_cap_id, root_nid in entries:
                    by_source[src_cid][ver].add((root_cap_id, root_nid))

        for src_cid in sorted(by_source):
            ver_map = by_source[src_cid]
            if len(ver_map) <= 1:
                continue
            sorted_vers = sorted(ver_map)
            capsule_ids = sorted(
                {cap_id for pairs in ver_map.values() for cap_id, _ in pairs}
            )
            node_ids = sorted({nid for pairs in ver_map.values() for _, nid in pairs})
            importers_by_version = {
                f"v{v}": sorted({cap_id for cap_id, _ in ver_map[v]})
                for v in sorted_vers
            }
            ver_summary = ", ".join(
                f"@v{v} (via {', '.join(importers_by_version[f'v{v}'])})"
                for v in sorted_vers
            )
            findings.append(
                CompositionFinding(
                    tier="L1",
                    code="DIAMOND_VERSION_SKEW",
                    severity="warning",
                    message=(
                        f"Diamond dependency version skew on upstream canvas '{src_cid}': "
                        f"co-mounted capsules depend on conflicting versions {ver_summary}."
                    ),
                    capsule_ids=capsule_ids,
                    node_ids=node_ids,
                    details={
                        "source_canvas_id": src_cid,
                        "versions": sorted_vers,
                        "importers_by_version": importers_by_version,
                    },
                )
            )
        return findings

    def _run_l2_deterministic(
        self,
        mounted: list[tuple[Node, Capsule]],
    ) -> list[CompositionFinding]:
        findings: list[CompositionFinding] = []

        # Track anchored constraints and assumptions per (domain, key) across mounted capsules.
        # Each entry: (capsule_id, node_id, kind, value, severity, statement)
        anchored: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        provided_constraints: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

        for node, cap in mounted:
            for cons in cap.contract.constraints:
                dk = _norm_key(cons.domain, cons.key)
                val = _norm_val(cons.value)
                if dk is None:
                    continue
                entry = {
                    "capsule_id": cap.id,
                    "node_id": node.id,
                    "role": "constraint",
                    "value": val,
                    "severity": cons.severity,
                    "statement": cons.statement,
                }
                anchored[dk].append(entry)
                provided_constraints[dk].append(entry)

            for assump in cap.contract.assumptions:
                dk = _norm_key(assump.domain, assump.key)
                val = _norm_val(assump.expected_value)
                if dk is None:
                    continue
                anchored[dk].append(
                    {
                        "capsule_id": cap.id,
                        "node_id": node.id,
                        "role": "assumption",
                        "value": val,
                        "severity": "hard" if assump.required else "soft",
                        "required": assump.required,
                        "statement": assump.statement,
                    }
                )

        # 1. Cross-capsule key/value conflict checks
        for (domain, key), entries in sorted(anchored.items()):
            valued = [e for e in entries if e["value"] is not None]
            if len(valued) < 2:
                continue
            distinct_capsules = {e["capsule_id"] for e in valued}
            distinct_values = {e["value"] for e in valued}
            if len(distinct_capsules) < 2 or len(distinct_values) < 2:
                continue
            # Emit one consolidated conflict per (domain, key) across conflicting capsules.
            is_hard = any(e["severity"] == "hard" for e in valued)
            capsule_ids = sorted(distinct_capsules)
            node_ids = sorted({e["node_id"] for e in valued})
            pairs_desc = "; ".join(
                f"{e['capsule_id']} ({e['role']}={e['value']}: {e['statement'][:80]})"
                for e in valued
            )
            findings.append(
                CompositionFinding(
                    tier="L2",
                    code="CONSTRAINT_KEY_CONFLICT",
                    severity="error" if is_hard else "warning",
                    message=(
                        f"Conflicting contract anchor '{domain}.{key}' across co-mounted "
                        f"capsules: {pairs_desc}"
                    ),
                    capsule_ids=capsule_ids,
                    node_ids=node_ids,
                    details={
                        "domain": domain,
                        "key": key,
                        "entries": [
                            {
                                "capsule_id": e["capsule_id"],
                                "role": e["role"],
                                "value": e["value"],
                                "statement": e["statement"],
                            }
                            for e in valued
                        ],
                    },
                )
            )

        # 2. Unsatisfied required assumptions (when no co-mounted provider matches)
        for node, cap in mounted:
            for assump in cap.contract.assumptions:
                if not assump.required:
                    continue
                dk = _norm_key(assump.domain, assump.key)
                if dk is None:
                    continue
                expected = _norm_val(assump.expected_value)
                providers = [
                    p for p in provided_constraints.get(dk, []) if p["capsule_id"] != cap.id
                ]
                satisfied = any(
                    expected is None or p["value"] == expected for p in providers
                )
                # Skip when a conflicting provider already emitted CONSTRAINT_KEY_CONFLICT
                has_conflict = any(
                    expected is not None and p["value"] is not None and p["value"] != expected
                    for p in providers
                )
                if not satisfied and not has_conflict:
                    findings.append(
                        CompositionFinding(
                            tier="L2",
                            code="UNSATISFIED_ASSUMPTION",
                            severity="warning",
                            message=(
                                f"Capsule '{cap.id}' requires assumption '{dk[0]}.{dk[1]}'"
                                + (f"={expected}" if expected else "")
                                + f" ({assump.statement}), but no co-mounted capsule provides it."
                            ),
                            capsule_ids=[cap.id],
                            node_ids=[node.id],
                            details={
                                "domain": dk[0],
                                "key": dk[1],
                                "expected_value": expected,
                                "statement": assump.statement,
                            },
                        )
                    )

        # 3. Stale or superseded mounted Capsules
        latest_by_canvas: dict[str, Capsule] = {}
        for c in self._store.list_capsules():
            prev = latest_by_canvas.get(c.source_canvas_id)
            if prev is None or c.source_version > prev.source_version:
                latest_by_canvas[c.source_canvas_id] = c

        for node, cap in mounted:
            latest = latest_by_canvas.get(cap.source_canvas_id)
            if latest is not None and latest.source_version > cap.source_version:
                findings.append(
                    CompositionFinding(
                        tier="L2",
                        code="STALE_CAPSULE_IMPORT",
                        severity="warning",
                        message=(
                            f"Mounted capsule '{node.title}' ({cap.id}) is at "
                            f"@v{cap.source_version}, while '{cap.source_canvas_id}' has "
                            f"newer capsule @v{latest.source_version} ({latest.id})."
                        ),
                        capsule_ids=[cap.id, latest.id],
                        node_ids=[node.id],
                        details={
                            "source_canvas_id": cap.source_canvas_id,
                            "current_version": cap.source_version,
                            "latest_version": latest.source_version,
                            "latest_capsule_id": latest.id,
                        },
                    )
                )

        return findings

    def _run_l3_semantic(
        self,
        mounted: list[tuple[Node, Capsule]],
        *,
        gateway: ProviderGateway | None,
        model: str,
        provider_name: str | None,
        timeout_seconds: float,
        semantic_reviewer: SemanticReviewCallable | None,
    ) -> list[CompositionFinding]:
        node_by_cap: dict[str, str] = {}
        payload_capsules: list[dict[str, Any]] = []
        for node, cap in mounted:
            node_by_cap[cap.id] = node.id
            payload_capsules.append(
                {
                    "capsule_id": cap.id,
                    "title": node.title,
                    "purpose": cap.contract.purpose,
                    "key_claims": [c.statement for c in cap.contract.key_claims],
                    "constraints": [
                        {
                            "statement": c.statement,
                            "domain": c.domain,
                            "key": c.key,
                            "value": c.value,
                            "severity": c.severity,
                        }
                        for c in cap.contract.constraints
                    ],
                    "assumptions": [
                        {
                            "statement": a.statement,
                            "domain": a.domain,
                            "key": a.key,
                            "expected_value": a.expected_value,
                            "required": a.required,
                        }
                        for a in cap.contract.assumptions
                    ],
                    "caveats": [c.condition for c in cap.contract.caveats_and_assumptions],
                }
            )

        raw_conflicts: list[dict[str, Any]] = []
        try:
            if semantic_reviewer is not None:
                raw_conflicts = semantic_reviewer(payload_capsules)
            elif gateway is not None:
                raw_conflicts = self._invoke_gateway_review(
                    gateway,
                    payload_capsules,
                    model=model,
                    provider_name=provider_name,
                    timeout_seconds=timeout_seconds,
                )
        except Exception:
            # Graceful fallback: never fail L1/L2 validation if L3 LLM call errors/times out.
            return []

        findings: list[CompositionFinding] = []
        valid_cap_ids = set(node_by_cap)
        for item in raw_conflicts:
            if not isinstance(item, dict):
                continue
            caps = [
                str(cid)
                for cid in (item.get("capsule_ids") or [])
                if str(cid) in valid_cap_ids
            ]
            msg = str(item.get("message") or item.get("summary") or "").strip()
            if not msg:
                continue
            severity = "error" if item.get("severity") == "error" else "warning"
            remediation = str(item.get("remediation") or "").strip()
            findings.append(
                CompositionFinding(
                    tier="L3",
                    code="SEMANTIC_CONTRACT_CONFLICT",
                    severity=severity,
                    message=msg,
                    capsule_ids=sorted(set(caps)),
                    node_ids=sorted({node_by_cap[c] for c in caps if c in node_by_cap}),
                    details={
                        "statements": item.get("statements") or [],
                        "remediation": remediation,
                    },
                )
            )
        return findings

    @staticmethod
    def _invoke_gateway_review(
        gateway: ProviderGateway,
        payload_capsules: list[dict[str, Any]],
        *,
        model: str,
        provider_name: str | None,
        timeout_seconds: float,
    ) -> list[dict[str, Any]]:
        from memcanvas.runtime.llm import ChatMessage

        client, _ = gateway.resolve(
            model,
            provider_name=provider_name,
            auto_discover=False,
        )
        client.timeout_seconds = min(float(client.timeout_seconds), timeout_seconds)
        client.max_retries = 0
        system_prompt = (
            "You are a strict semantic contract compatibility auditor for MemCanvas Capsules. "
            "Given compact Capsule contracts (claims, constraints, assumptions, caveats), "
            "identify ONLY genuine semantic conflicts or incompatible assumptions between "
            "distinct capsules. Return valid JSON ONLY with schema: "
            '{"conflicts": [{"capsule_ids": ["cap_a", "cap_b"], "severity": "warning"|"error", '
            '"message": "...", "statements": ["...", "..."], "remediation": "..."}]}. '
            'If there are no real conflicts, return {"conflicts": []}.'
        )
        user_prompt = json.dumps({"capsules": payload_capsules}, ensure_ascii=False)
        resp = client.generate(
            [
                ChatMessage(role="system", content=system_prompt),
                ChatMessage(role="user", content=user_prompt),
            ],
            [],
            temperature=0.0,
        )
        text = (resp.content or "").strip()
        match = _JSON_BLOCK_RE.search(text)
        if not match:
            return []
        parsed = json.loads(match.group(0))
        conflicts = parsed.get("conflicts") if isinstance(parsed, dict) else []
        return conflicts if isinstance(conflicts, list) else []
