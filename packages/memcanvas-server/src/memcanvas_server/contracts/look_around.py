"""Local patrol REST contracts."""

from typing import Literal, TypedDict

from pydantic import BaseModel


class LookAroundRequest(BaseModel, extra="forbid"):
    mode: Literal["quick", "deep"] = "quick"


class SuggestionAction(BaseModel, extra="forbid"):
    action: Literal["start", "dismiss"]


class BotSuggestion(TypedDict):
    id: str
    canvas_id: str
    bot_id: str
    dedupe_key: str
    source_kind: Literal["code_drift", "stale_worktree", "idle_item", "memory_salvage", "patrol"]
    target_ref: str | None
    title: str
    why: str
    ask: str
    status: Literal["open", "started", "dismissed", "expired"]
    created_at: str
    updated_at: str


class BotSuggestionsResponse(TypedDict):
    canvas_id: str
    bot_id: str
    suggestions: list[BotSuggestion]
    running: bool
    last_patrol_at: str | None


class LookAroundResponse(TypedDict):
    quiet: bool
    added: int
    suggestions: list[BotSuggestion]
    open_count: int
    last_patrol_at: str


class SuggestionActionResponse(TypedDict):
    suggestion: BotSuggestion
    ask: str
    target_ref: str | None
