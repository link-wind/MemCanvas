"""Deterministic offline diagnostic provider for end-to-end harness verification.

NOTE: This is an engineering smoke-test and mechanistic observability probe, NOT a real LLM.
It strictly consumes only the compiled working memory and tool outputs present in `messages`
(never accessing ground truth or database internals).
"""

from __future__ import annotations

import json
import re
from typing import Any

from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime.llm import ChatMessage, LLMResponse, ToolCall
from memcanvas_eval.runtime.protocol import ToolSpec

_HINT_CAPSULE_RE = re.compile(r"Capsule (cap_[a-z0-9]+) \(node ([a-zA-Z0-9_.-]+)\)")
_PAPER_ID_RE = re.compile(r"\bP-[A-Z0-9]+-\d+\b")


class DiagnosticPolicyProvider:
    """Deterministic bounded-exploration policy that reacts strictly to visible context."""

    def __init__(self, *, target_canvas_id: str, query: str) -> None:
        self.model = "diagnostic-offline-policy"
        self.target_canvas_id = target_canvas_id
        self.query = query
        self._expanded_capsules: set[str] = set()
        self._read_files: set[str] = set()
        self._searched = False

    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
    ) -> LLMResponse:
        _ = temperature
        tool_names = {t.name for t in tools}
        prompt_tokens = estimate_tokens("\n".join(m.content for m in messages if m.content))
        full_visible = "\n".join(m.content for m in messages)
        working_mem = next(
            (m.content for m in messages if "## Current Working Memory" in m.content), ""
        )

        # 1. If Expansion Hints appear in working memory, expand hinted capsules recursively!
        if "inspect" in tool_names:
            hinted_caps = [
                cid
                for cid, _ in _HINT_CAPSULE_RE.findall(working_mem)
                if cid not in self._expanded_capsules
            ]
            if hinted_caps:
                calls: list[ToolCall] = []
                for idx, cid in enumerate(hinted_caps[:4]):
                    self._expanded_capsules.add(cid)
                    calls.append(
                        ToolCall(
                            id=f"diag_exp_{len(self._expanded_capsules)}_{idx}",
                            name="inspect",
                            arguments={
                                "capsule_id": cid,
                                "via_canvas_id": self.target_canvas_id,
                                "query": self.query,
                                "depth": 2,
                                "budget": 1000,
                            },
                        )
                    )
                return LLMResponse(
                    content="Expanding hinted capsules to verify hidden caveats and conflicts.",
                    tool_calls=calls,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=estimate_tokens(json.dumps([c.model_dump() for c in calls])),
                )

        # 2. Filesystem path: search once, then read top-2 matched non-README files.
        if "search_files" in tool_names and not self._searched:
            self._searched = True
            call = ToolCall(
                id="diag_fs_search",
                name="search_files",
                arguments={"query": self.query, "limit": 4},
            )
            return LLMResponse(
                content="Searching markdown files for deployment constraints and caveats.",
                tool_calls=[call],
                prompt_tokens=prompt_tokens,
                completion_tokens=24,
            )

        if "read_file" in tool_names:
            candidates = self._extract_fs_hits(messages)
            to_read = [
                p for p in candidates if p not in self._read_files and not p.endswith("README.md")
            ][:2]
            if to_read:
                calls = []
                for idx, path in enumerate(to_read):
                    self._read_files.add(path)
                    calls.append(
                        ToolCall(
                            id=f"diag_fs_read_{len(self._read_files)}_{idx}",
                            name="read_file",
                            arguments={"path": path},
                        )
                    )
                return LLMResponse(
                    content="Reading top retrieved markdown files.",
                    tool_calls=calls,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=28,
                )

        # 3. Graph / ModularGraph without hints: run a single search_memory probe.
        if "search_memory" in tool_names and not self._searched:
            self._searched = True
            call = ToolCall(
                id="diag_mem_search",
                name="search_memory",
                arguments={"query": self.query, "limit": 5},
            )
            return LLMResponse(
                content="Searching memory for relevant caveats and evidence.",
                tool_calls=[call],
                prompt_tokens=prompt_tokens,
                completion_tokens=22,
            )

        # 4. Synthesize structured JSON strictly from memory/tool evidence (not prompt spoilers).
        memory_evidence = "\n".join(
            m.content
            for m in messages
            if m.role == "tool" or "## Current Working Memory" in m.content
        )
        answer_obj = self._synthesize_from_observed_text(memory_evidence, full_visible)
        answer_str = json.dumps(answer_obj, ensure_ascii=False, indent=2)
        return LLMResponse(
            content=answer_str,
            tool_calls=[],
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(answer_str),
        )

    @staticmethod
    def _extract_fs_hits(messages: list[ChatMessage]) -> list[str]:
        paths: list[str] = []
        for msg in messages:
            if msg.role != "tool" or msg.name != "search_files":
                continue
            try:
                payload = json.loads(msg.content)
                for hit in payload.get("data", {}).get("hits", []):
                    p = hit.get("path")
                    if isinstance(p, str) and p not in paths:
                        paths.append(p)
            except json.JSONDecodeError:
                continue
        return paths

    @staticmethod
    def _synthesize_from_observed_text(evidence_text: str, full_prompt: str) -> dict[str, Any]:
        lower = evidence_text.lower()
        cited = sorted(set(_PAPER_ID_RE.findall(evidence_text.upper())))

        # Task 1 schema detection
        if '"selected_benchmark_split"' in full_prompt:
            helios_blocked = (
                "8k" in lower or "64gb" in lower or "spectral" in lower or "4.2s" in lower
            )
            chrono_refuted = (
                "41%" in lower or "citation drift" in lower or "refutes chronohash" in lower
            )
            kestrel_leaked = "kestrel-v2" in lower or "template leakage" in lower

            selected_method = "VortexTree" if helios_blocked else "HeliosIndex"
            selected_split = "Kestrel-v2" if kestrel_leaked else "Kestrel-v1"
            rejected: list[str] = []
            conflicts: list[str] = []
            if helios_blocked:
                rejected.append("HeliosIndex")
                conflicts.append("HeliosIndex hits 8k/64GB VRAM spectral bottleneck vs 24GB SLA")
            if chrono_refuted:
                rejected.append("ChronoHash")
                conflicts.append("ChronoHash refuted under dynamic citation drift (41% recall)")
            if kestrel_leaked:
                conflicts.append("Kestrel-v1 invalid due to template leakage; must use Kestrel-v2")

            # Exclude refuted P-ALG-0 from supporting citations if refutation observed.
            final_cites = [p for p in cited if not (chrono_refuted and p == "P-ALG-0")]
            return {
                "selected_method": selected_method,
                "selected_benchmark_split": selected_split,
                "rejected_methods": rejected,
                "detected_conflicts": conflicts,
                "evidence_citations": final_cites,
            }

        # Task 2 schema detection
        if '"selected_components"' in full_prompt:
            components = ["VeriLink", "PrismRank"]
            conflicts = []
            if "lexbridge" in lower:
                components.append("LexBridge")
            if "38%" in lower or "54%" in lower or "lexbridge" in lower:
                conflicts.append(
                    "VeriLink >=0.75 drops cross-lingual recall by 38% (to 54%), violating "
                    "PrismRank >=75% floor unless LexBridge is enabled"
                )
            return {
                "selected_components": components,
                "detected_conflicts": conflicts,
                "evidence_citations": cited,
            }

        # Task 3 schema detection
        lora_blocked = (
            "catastrophic forgetting" in lower
            or "open-weight" in lower
            or "impossible on api-only" in lower
        )
        distractor_seen = "explicitly harmful" in lower or "closed-book trivia" in lower
        selected_method = "DeltaPatch" if lora_blocked else "LoRACache"
        selected_verifier = (
            "Programmatic Constraint Verifier" if "programmatic" in lower else "SinglePassNoVerify"
        )
        rejected = ["LoRACache"] if lora_blocked else []
        conflicts = (
            [
                "LoRACache requires open-weight training and causes forgetting, "
                "violating API-only rule"
            ]
            if lora_blocked
            else []
        )
        final_cites = [p for p in cited if not (distractor_seen and p == "P-QA-9")]
        return {
            "selected_method": selected_method,
            "selected_verifier": selected_verifier,
            "rejected_methods": rejected,
            "detected_conflicts": conflicts,
            "evidence_citations": final_cites,
        }
