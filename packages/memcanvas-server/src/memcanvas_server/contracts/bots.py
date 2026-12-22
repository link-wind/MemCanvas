"""Wire projections for bots responses."""

from typing import Any, Literal, NotRequired, TypedDict

from .artifacts import MemoryReceipt
from .runs import AutoMemoryUpdate, ChangedFileStat, MemoryHit
from .sessions import AgentInboxItem, AgentTraceToolCall


class WorkbenchBot(TypedDict):
    default_agent: NotRequired[str | None]
    default_model: NotRequired[str | None]
    default_effort: NotRequired[str | None]
    id: str
    canvas_id: str
    name: str
    role: str
    coordinator: int
    archived: int
    home_session_id: str


class BotTaskAttemptsItem(TypedDict):
    attempt_id: str
    current: NotRequired[bool]
    memory_candidates: NotRequired[list[MemoryReceipt]]
    waiting_for: NotRequired[list[str]]
    position: NotRequired[int]
    title: NotRequired[str]
    node_id: NotRequired[str]
    item_id: NotRequired[str]
    item_key: NotRequired[str]
    status: NotRequired[str]
    plan_revision: NotRequired[int]
    attempt: int
    run_id: str | None
    session_id: str | None
    checkout_id: str | None


class BotTask(TypedDict):
    number: int
    bot_id: str
    title: str
    status: str
    kind: Literal["session", "plan", "task"]
    source_id: str
    task_id: NotRequired[str]
    goal: NotRequired[str]
    draft_status: NotRequired[str]
    active_plan_id: NotRequired[str | None]
    active_draft_revision: NotRequired[int]
    pending_decision_count: NotRequired[int]
    session_ids: list[str]
    attempts: list[BotTaskAttemptsItem]
    created_at: str
    updated_at: str


class BotEvent(TypedDict):
    reasoning_text: NotRequired[str | None]
    reasoning_duration_ms: NotRequired[int | None]
    tool_calls: NotRequired[list[AgentTraceToolCall]]
    memory_updates: NotRequired[list[AutoMemoryUpdate]]
    memory_hits: NotRequired[list[MemoryHit]]
    changed_file_stats: NotRequired[list[ChangedFileStat]]
    follow_up_of_attempt_id: NotRequired[str | None]
    id: str
    session_id: str
    cursor: int
    created_at: str
    finished_at: NotRequired[str | None]
    prompt: str
    summary: str
    status: str
    checkout_id: NotRequired[str | None]
    task_id: NotRequired[str | None]
    message_type: NotRequired[str | None]
    event_id: NotRequired[str | None]
    event_cursor: NotRequired[int | None]
    payload: NotRequired[dict[str, Any]]


class BotView(TypedDict):
    workspace_id: str
    canvas_id: str
    bot_id: str
    bots: list[WorkbenchBot]
    writable: bool
    tasks: list[BotTask]
    timeline: list[BotEvent]
    inbox: NotRequired[list[AgentInboxItem]]
    pending_decision_count: NotRequired[int]
    watermark: int
    before: int | None
    state_rev: int
