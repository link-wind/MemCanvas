"""Shared run results, trace models, and tool accounting helpers."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from memcanvas.runtime.cost import CostSummary

_MAINTENANCE_TOOLS = frozenset(
    {"upsert_node", "link_nodes", "pack_canvas", "import_capsule", "write_file", "summarize_dir"}
)
_EXPAND_TOOLS = frozenset({"inspect", "read_file"})
_SEARCH_TOOLS = frozenset({"search_memory", "search_files"})


class StepTrace(BaseModel):
    step: int
    compiled_tokens: int
    expansion_hint_count: int
    omitted_ref_count: int
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    assistant_content: str = ""


class AgentRunResult(BaseModel):
    task_id: str
    backend_name: str
    agent_id: str
    final_answer: str
    parsed_json: dict[str, Any] | None = None
    steps_taken: int
    terminated_reason: str
    cost: CostSummary
    traces: list[StepTrace] = Field(default_factory=list)


STRUCTURED_SYSTEM_PROMPT = (
    "You are a rigorous scientific research assistant working in a structured memory workspace.\n"
    "Follow these strict rules:\n"
    "1. Ground every technical decision and claim in explicit citations from workspace memory.\n"
    "2. Check for caveats, limitations, contradictions, and superseded findings before deciding.\n"
    "3. If expansion hints or summaries indicate hidden constraints, inspect underlying evidence.\n"
    "4. Return your final answer strictly as a valid JSON object matching the task schema."
)


def _extract_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3:
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(stripped[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
        return None
