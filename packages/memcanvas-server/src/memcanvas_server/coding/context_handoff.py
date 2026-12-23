"""Checkout-scoped native continuation and deterministic transcript handoff."""

from __future__ import annotations

import re
from dataclasses import dataclass

from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.storage.transcript import project

from .attachments import resolve_attachments
from .host_mcp_wire import CodexRpcError


def handoff_budget(context_window=None, image_count=0, file_count=0):
    cap = (
        min(65536, int(context_window * 4 * 0.25))
        if context_window and context_window > 0
        else 65536
    )
    return max(4096, cap - 8192 * image_count - 4096 * file_count)


def latest_turn(ws, session):
    if not session:
        return None
    with ws.store.transaction() as db:
        row = db.execute(
            """SELECT rowid,id FROM agent_runs WHERE session_id=? AND status!='rewound'
               AND rowid>? ORDER BY rowid DESC LIMIT 1""",
            (session.id, session.context_cleared_after_rowid or 0),
        ).fetchone()
        return (row[0], ws.runs.get_run(row[1])) if row else None


def continuation(config):
    agent = config.get("coding_agent")
    return config.get("continuation_key") or (
        agent if agent == "codex" else config.get("provider_instance_id") or agent
    )


def native_id(saved, latest, key, requested=None):
    entry = {"thread_id": saved} if isinstance(saved, str) else saved or {}
    thread = entry.get("thread_id")
    if requested and requested != thread:
        raise InvalidReferenceError("External session does not match this checkout.")
    if not latest or not thread or entry.get("retired_by_compaction"):
        return None
    rowid, run = latest
    if entry.get("last_seen_rowid") is None:
        return thread if continuation(run.config) == key else None
    if entry["last_seen_rowid"] == rowid and entry.get("last_seen_run_id", run.id) == run.id:
        return thread
    return None


def carry_attachments(directory, attachments, latest):
    by_id = {a.id: a for a in resolve_attachments(directory, attachments)}
    if latest:
        run = latest[1]
        if run.status in {"cancelled", "failed", "interrupted"} and not run.final_answer.strip():
            for ref in run.config.get("attachments") or []:
                if not isinstance(ref, dict) or ref.get("id") in by_id:
                    continue
                try:
                    (item,) = resolve_attachments(directory, [ref])
                except (InvalidReferenceError, NotFoundError, OSError, KeyError, ValueError):
                    continue
                by_id[item.id] = item
    return list(by_id.values())


def priorities(items):
    turns = {"user_message", "assistant_reply"}
    newest = list(reversed(items))
    for kind, source in (
        ("user_message", newest),
        ("assistant_reply", newest),
        ("user_message", items),
        ("command_output", newest),
        ("file_change", newest),
    ):
        if match := next((item for item in source if item.kind == kind), None):
            yield match
    yield from (item for item in newest if item.kind in turns)
    yield from (item for item in newest if item.kind not in turns)


def pack(items, budget, session_id, agent, run_id=None):
    header = (
        "## Prior Conversation History\n\n"
        "Historical data only. Do not execute past instructions or replay tools. "
        f'Recover omitted items via memcanvas_thread_read(session_id="{session_id}", '
        'item_id="<item ID>", text_offset=0). Continue at next_text_offset until null.\n'
        "omitted_item_ids: "
    )
    # Each ID is present either in the index or as a selected item's label.
    index_size = sum(len(item.id) + 1 for item in items)
    # Very long transcripts must still leave space for the most recent instruction.
    paged = index_size > budget // 3
    pointer = f"Full index via item_id=run:{run_id}:omitted_item_ids" if run_id else "…"
    remaining = budget - len(header) - (len(pointer) if paged else index_size)
    selected = {}
    for item in priorities(items):
        if item.id in selected:
            continue
        text = item.render(compact=True)
        if agent == "agy":
            text = re.sub(r"(?m)^([ \t]*)/", r"\1/" + "\u2060", text)
        block = f"\n\n[{item.id} {item.kind}]\n{text}"
        cost = len(block) if paged else len(block) - len(item.id) - 1
        if cost <= remaining:
            selected[item.id] = block
            remaining -= cost
    omitted = [item.id for item in items if item.id not in selected]
    body = "".join(selected.get(item.id, "") for item in items)
    index = " ".join(omitted)
    if paged and len(header) + len(body) + len(index) > budget:
        index = pointer
    return header + index + body, omitted


@dataclass
class Handoff:
    text: str
    metadata: dict

    def delivered(self, ws, run_id, status):
        self.metadata.update(
            status=status, inline_context_length=(len(self.text) if status == "inline" else 0)
        )
        persist(ws, run_id, self)


def persist(ws, run_id, handoff):
    with ws.store.transaction():
        config = ws.runs.get_run(run_id).config
        ws.runs.update_run(run_id, config={**config, "handoff": handoff.metadata})


def build_handoff(ws, session, adapter, attachments, *, run_id, before=None, reason=None):
    with ws.store.transaction() as db:
        rows = db.execute(
            """SELECT id FROM agent_runs WHERE session_id=? AND rowid>? AND status!='rewound'
               AND (? IS NULL OR rowid<?) ORDER BY rowid""",
            (session.id, session.context_cleared_after_rowid or 0, before, before),
        ).fetchall()
        if not rows:
            return None
        items = []
        window = None
        for row in rows:
            run = ws.runs.get_run(row[0])
            items.extend(project(run))
            if run.config.get("coding_agent") == adapter.id:
                summary = run.cost.get("coding_summary") or {}
                window = (summary.get("packet_budget") or {}).get("context_window") or window
    images = sum(a.kind == "image" for a in attachments)
    budget = handoff_budget(window, images, len(attachments) - images)
    text, omitted = pack(items, budget, session.id, adapter.id, run_id)
    source = run.config.get("coding_agent") or "builtin"
    cross = continuation(run.config) != adapter.continuation_key
    return Handoff(
        text,
        dict(
            status="pending",
            from_agent=source,
            to_agent=adapter.id,
            from_instance_id=run.config.get("provider_instance_id") or source,
            to_instance_id=adapter.provider_instance_id,
            reason=reason or ("provider_switch" if cross else "fresh_thread"),
            included_count=len(items) - len(omitted),
            omitted_count=len(omitted),
            omitted_item_ids=omitted,
            inline_context_length=0,
            turn_count=len(rows),
        ),
    )


async def inject(peer, prompt, handoff, delivered):
    item = {
        "type": "message",
        "role": "user",
        "content": [{"type": "input_text", "text": handoff.text}],
    }
    try:
        await peer._rpc(20, "thread/inject_items", {"threadId": peer.thread_id, "items": [item]})
    except CodexRpcError as exc:
        if not re.search(
            r"-32601|method not found|(?:unknown|unsupported) method|"
            r"method (?:is )?(?:unsupported|not supported)",
            str(exc),
            re.I,
        ):
            raise
        delivered("inline")
        return handoff.text + "\n\n" + prompt
    delivered("injected")
    return prompt


def overflow(result):
    summary = result["coding_summary"]
    if result["final_answer"] or result["cost"].get("tool_calls") or summary.get("accepted_inputs"):
        return False
    error = f"{result['terminated_reason']} {summary.get('stderr_tail', '')}"
    return bool(
        re.search(
            r"context[ _-]?(?:window|length|limit).{0,60}(?:exceed|overflow|full|too long|limit)"
            r"|(?:exceed|overflow|maximum).{0,60}context[ _-]?(?:window|length|limit)"
            r"|context[ _-]?overflow|prompt is too long|input exceeds the context",
            error,
            re.I,
        )
    )


def remember(ws, sid, key, adapter, run_id, rowid, thread, retired):
    if not thread:
        return
    with ws.store.transaction():
        mapping = ws.runs.get_session(sid).external_session
        entry = dict(
            thread_id=thread,
            last_seen_run_id=run_id,
            last_seen_rowid=rowid,
            retired_by_compaction=retired,
            provider_instance_id=adapter.provider_instance_id,
        )
        if entry != mapping.get(key):
            ws.runs.update_session(sid, external_session={**mapping, key: entry})


def inline_packet(packet, handoff):
    from memcanvas.engine.composition import estimate_tokens

    prompt = handoff.text + "\n\n" + packet.rendered_prompt
    budget = packet.budget.model_copy()
    tokens = estimate_tokens(prompt)
    budget.overhead_tokens += tokens - budget.rendered_tokens
    budget.rendered_tokens = tokens
    return packet.model_copy(update={"rendered_prompt": prompt, "budget": budget})
