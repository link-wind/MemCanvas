"""Unified 5-state Work Item projection and quiet worker-to-Bot visibility policy."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

WorkState = Literal["working", "waiting", "needs_you", "done", "canceled"]
EventVisibility = Literal["coordinator_only", "user_facing"]

COORDINATOR_ONLY_TYPES = frozenset({"progress", "heartbeat", "agent_qa", "memory_context"})
_NEEDS_YOU = frozenset(
    {
        "needs_you",
        "question",
        "approval",
        "decision",
        "failed",
        "interrupted",
        "uncertain",
        "awaiting_verification",
    }
)
_WORKING = frozenset({"running", "claiming", "working"})
_DONE = frozenset({"completed", "verified", "finished", "done"})
_CANCELED = frozenset({"cancelled", "canceled", "archived"})


def event_visibility(message_type: str | None) -> EventVisibility:
    """Intermediate worker chatter stays coordinator-only; human gates and turns face the user."""
    return "coordinator_only" if message_type in COORDINATOR_ONLY_TYPES else "user_facing"


def project_work_state(
    status: str,
    *,
    kind: str = "task",
    pending_count: int = 0,
    attempt_statuses: Iterable[str] = (),
) -> WorkState:
    """Collapse heterogeneous raw task/session/plan statuses into 5 canonical user states."""
    if kind == "plan":
        return "canceled" if status in _CANCELED else "done"
    if status in _CANCELED:
        return "canceled"
    if status in _DONE:
        return "done"
    attempts = tuple(attempt_statuses)
    if pending_count > 0 or status in _NEEDS_YOU or any(s in _NEEDS_YOU for s in attempts):
        return "needs_you"
    if status in _WORKING or any(s in _WORKING for s in attempts):
        return "working"
    return "waiting"


def _pending_for_task(task: dict[str, Any], pending: Iterable[dict[str, Any]]) -> int:
    count = int(task.get("pending_decision_count") or 0)
    if count:
        return count
    sessions = set(task.get("session_ids") or ())
    task_id = task.get("source_id") if task.get("kind") == "task" else None
    runs = {a.get("run_id") for a in task.get("attempts") or () if a.get("run_id")}
    return sum(
        1
        for item in pending
        if (item.get("kind") != "decision" or item.get("status") == "pending")
        and (
            (task_id and item.get("task_id") == task_id)
            or (item.get("run_id") and item.get("run_id") in runs)
            or (not item.get("task_id") and item.get("session_id") in sessions)
        )
    )


def annotate_tasks(
    tasks: list[dict[str, Any]], pending: Iterable[dict[str, Any]] = ()
) -> list[dict[str, Any]]:
    pending_list = list(pending)
    for task in tasks:
        current_statuses = [
            str(a.get("status") or "")
            for a in task.get("attempts") or ()
            if a.get("current") is not False
        ]
        task["work_state"] = project_work_state(
            str(task.get("status") or ""),
            kind=str(task.get("kind") or "task"),
            pending_count=_pending_for_task(task, pending_list),
            attempt_statuses=current_statuses,
        )
    return tasks


def annotate_timeline(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for entry in timeline:
        entry["visibility"] = event_visibility(entry.get("message_type"))
    return timeline
