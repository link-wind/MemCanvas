from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AgentEventType = Literal[
    "run.started",
    "step.started",
    "llm.delta",
    "llm.completed",
    "tool.approval_required",
    "tool.question_required",
    "tool.interaction_resolved",
    "coding.phase",
    "coding.turn_ready",
    "coding.input_accepted",
    "coding.context_usage",
    "tool.called",
    "tool.completed",
    "run.completed",
    "run.cancelled",
    "run.failed",
]


class AgentEvent(BaseModel):
    """Structured lifecycle event emitted by a local coding agent."""

    run_id: str
    event_type: AgentEventType
    step: int = 0
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    payload: dict[str, Any] = Field(default_factory=dict)


class HITLDecision(BaseModel):
    """Human-in-the-loop approval decision for gated mutating tool calls."""

    approval_id: str
    approved: bool
    reason: str = ""
    approve_all_in_run: bool = False


class UserQuestionResponse(BaseModel):
    """Structured answer returned from an interactive `ask_user` option card."""

    question_id: str
    attachment_context: str = ""
    answers: list[dict[str, Any]] = Field(default_factory=list)
    skipped: bool = False
