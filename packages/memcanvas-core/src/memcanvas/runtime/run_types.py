"""Persisted run results and step traces."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from memcanvas.runtime.cost import CostSummary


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
