"""Project the current plan into a read-only, bounded coordination brief."""

from __future__ import annotations

import re
from collections import defaultdict

from .handoff import digest, redact

# Resolve ambiguous launches and human requests before proposing any new work.
PRIORITY = (
    "check_launch",
    "decision",
    "question",
    "approval",
    "check_plan",
    "retry",
    "inspect",
    "merge",
    "verify",
    "watch",
    "wait",
    "queued",
    "verified",
    "stopped",
)


def excerpt(value: str | None, limit: int = 240) -> str:
    text = redact(value or "")
    text = re.sub(r"(?i)\b(?:https?|file)://\S+|(?<![\w.])(?:[a-z]:[\\/]|~/|/)[^\s]+", "[…]", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _action(task, item, row, request, revised):
    status = item["status"]
    if task["cancel_requested"] or task["status"] == "cancelled":
        return "stopped"
    if status == "uncertain":
        return "check_launch"
    if request:
        return request["kind"] if request["kind"] in ("decision", "question") else "approval"
    if status == "verified":
        return "verified"
    if "pending_decision" in row["blockers"]:
        return "wait"
    if (
        item["stale"]
        or revised
        or set(row["blockers"]).intersection(
            {
                "target_commit_changed",
                "target_commit_mismatch",
                "upstream_merge_required",
                "revision_pending",
                "stale",
            }
        )
    ):
        return "check_plan"
    if status in ("failed", "interrupted", "cancelled"):
        return "retry" if task["status"] == "running" else "inspect"
    if status == "awaiting_verification":
        if row["needs_merge"]:
            return "merge"
        if row["unexpected_changes"] or row["failed_commands"] or row["risks"] or row["omissions"]:
            return "inspect"
        return "verify"
    if status == "pending":
        return "wait" if row["blockers"] else "queued"
    return "watch"


def _affected(key, children):
    """Only count queued descendants, once even when a diamond joins."""
    seen = {}
    pending = list(children[key])
    while pending:
        child = pending.pop()
        if child not in seen:
            seen[child] = None
            pending.extend(children[child])
    return sorted(seen)


def build_brief(snap):
    task = snap["task"]
    plan = snap["active_plan"]
    if not plan:
        return None
    # Carried items can legitimately point to an attempt from an earlier revision.
    attempts = {a["id"]: a for a in snap["attempts"]}
    items = {item["id"]: item for item in snap["items"]}
    changed = set((snap["plan_diff"] or {}).get("affected_future_items", []))
    requests = defaultdict(list)
    for req in snap["inbox"]:
        requests[req["attempt_id"]].append(req)
    children = defaultdict(list)
    for item in items.values():
        if item["status"] == "pending":
            for dep in item["depends_on_item_ids"]:
                if items[dep]["status"] != "verified":
                    children[items[dep]["item_key"]].append(item["item_key"])

    rows = []
    identities = []
    interactions = {}
    for item in items.values():
        attempt = attempts[item["attempt_id"]]
        packet = attempt.get("handoff") or {}
        key = item["item_key"]
        prompts = sorted(
            requests[attempt["id"]],
            key=lambda r: (r["kind"] != "decision", r["kind"] != "question", r["interaction_id"]),
        )
        req = prompts[0] if prompts else None
        if req:
            interactions[attempt["id"]] = req["interaction_id"]
        deps = [items[i] for i in item["depends_on_item_ids"]]
        reasons = snap["blocking_reasons"].get(item["id"], [])
        row = dict(
            key=key,
            title=excerpt(item["title"], 96),
            attempt=item["attempt"],
            status=item["status"],
            dependencies=[i["item_key"] for i in deps],
            waiting_for=[i["item_key"] for i in deps if i["status"] != "verified"]
            if item["status"] == "pending"
            else [],
            affected=_affected(key, children),
            blockers=[r for r in reasons if r != item["status"]],
            criteria=[excerpt(text, 120) for text in (item.get("acceptance_criteria") or [])[:3]],
            summary=excerpt(packet.get("summary")),
            retest=excerpt(packet.get("candidate_test_summary"), 160),
            failure=excerpt(attempt.get("error"), 160),
            needs_merge=item["execution_location"] == "worktree"
            and item["permission_mode"] != "read-only"
            and not packet.get("merged_sha")
            and item["status"] == "awaiting_verification",
            merged=bool(packet.get("merged_sha")),
            files=len(packet.get("changed_files") or []),
            unexpected_changes=len(packet.get("unexpected_source_changes") or []),
            failed_commands=sum(
                c.get("exit_code") not in (None, 0) for c in packet.get("commands") or []
            ),
            risks=len(packet.get("open_risks") or []),
            omissions=len(packet.get("omissions") or []),
        )
        row["action"] = _action(task, item, row, req, key in changed)
        rows.append(row)
        identities.append(
            (
                attempt["id"],
                attempt.get("run_status"),
                attempt.get("candidate_checkout_id"),
                packet.get("merged_sha"),
                packet.get("tested_sha"),
                packet.get("candidate_tested_sha"),
                item["stale"],
                [(r["interaction_id"], r.get("version")) for r in prompts],
            )
        )
    rows.sort(key=lambda r: (PRIORITY.index(r["action"]), -len(r["affected"])))
    draft = next(d for d in snap["drafts"] if d["revision"] == plan["draft_revision"])
    data = dict(
        goal=excerpt(draft["goal"], 480),
        revision=plan["draft_revision"],
        status=task["status"],
        stopping=bool(task["cancel_requested"]),
        items=rows,
    )
    version = digest(
        [
            task["canvas_id"],
            task["id"],
            plan["id"],
            snap["draft"]["revision"],
            snap["draft"]["status"],
            identities,
            data,
        ]
    )
    return dict(version=version, data=data, interactions=interactions)
