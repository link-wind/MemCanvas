"""Validate and answer inbound Codex approval and question requests."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from memcanvas.runtime import HITLDecision, UserQuestionResponse

from ..driver import PermissionMode

if TYPE_CHECKING:
    from ..codex_app_server import CodexAppServer
Frame = dict[str, Any]
_APPROVALS = {
    "item/commandExecution/requestApproval": "codex.command",
    "item/fileChange/requestApproval": "codex.fileChange",
}
_QUESTION = "item/tool/requestUserInput"


@dataclass
class Pending:
    key: str
    item_id: str
    future: asyncio.Future
    question_ids: list[str]


def remove(peer: CodexAppServer, request_id, *, notify=True):
    request = peer.pending.pop(request_id, None)
    if not request:
        return
    request.future.cancel()
    active = peer.active
    active.pending_approvals.pop(request.key, None)
    active.pending_approval_meta.pop(request.key, None)
    active.pending_questions.pop(request.key, None)
    active.pending_question_meta.pop(request.key, None)
    if notify:
        future = request.future
        result = None if future.cancelled() or future.exception() else future.result()
        reason = result.reason if isinstance(result, HITLDecision) else ""
        peer.publish(
            "tool.interaction_resolved",
            interaction_id=request.key,
            **({"reason": reason} if reason else {}),
        )


async def reply(peer: CodexAppServer, request_id, request: Pending):
    result = request.future.result()
    if isinstance(result, HITLDecision):
        response = {"decision": "accept" if result.approved else "decline"}
    else:
        assert isinstance(result, UserQuestionResponse)
        answers = {}
        for key, row in zip(
            request.question_ids, [] if result.skipped else result.answers, strict=False
        ):
            values = [s for s in row.get("selected", []) if isinstance(s, str)]
            other = row.get("other_text")
            if isinstance(other, str) and other.strip():
                values.append(other.strip())
            if not answers and result.attachment_context:
                values.append(result.attachment_context)
            answers[key] = {"answers": values}
        response = {"answers": answers}
    await peer.send(id=request_id, result=response)
    remove(peer, request_id)


async def handle_request(peer: CodexAppServer, msg: Frame, permission: PermissionMode):
    rid, method, p = msg["id"], msg["method"], msg.get("params") or {}
    if rid in peer.seen:
        return
    peer.seen.add(rid)
    current = (
        bool(peer.turn_id)
        and p.get("threadId") == peer.thread_id
        and p.get("turnId") == peer.turn_id
        and bool(p.get("itemId"))
        and p["itemId"] not in peer.closed_items
    )
    if method == "item/permissions/requestApproval":
        # Do not grant additional filesystem, network or session-wide privileges.
        await peer.send(id=rid, result={"permissions": {}, "scope": "turn"})
        return
    if method == "mcpServer/elicitation/request":
        await peer.send(id=rid, result={"action": "decline", "content": None, "_meta": None})
        return
    if method not in _APPROVALS and method != _QUESTION:
        await peer.send(id=rid, error={"code": -32601, "message": "Unsupported Codex request"})
        return
    key = "codex_" + uuid.uuid4().hex
    future = asyncio.get_running_loop().create_future()
    item_id = p.get("itemId")
    if method in _APPROVALS:
        if (
            not current
            or not peer.active.capabilities.approvals
            or permission != "ask"
            or p.get("grantRoot")
            or p.get("additionalPermissions")
            or p.get("kind") == "writeStdin"
            or (
                "availableDecisions" in p
                and p["availableDecisions"] is not None
                and "accept" not in p["availableDecisions"]
            )
        ):
            await peer.send(id=rid, result={"decision": "decline"})
            return
        args = {
            k: p[k]
            for k in (
                "command",
                "cwd",
                "reason",
                "grantRoot",
                "networkApprovalContext",
                "kind",
                "environmentId",
            )
            if p.get(k) is not None
        }
        if method == "item/fileChange/requestApproval":
            args["changes"] = peer.items.get(item_id, {}).get("changes", [])
        elif not args.get("command") and not p.get("approvalId"):
            command = peer.items.get(item_id, {})
            args.update(command=command.get("command"), cwd=command.get("cwd"))
        if (
            not args.get("command")
            and not args.get("changes")
            and not args.get("networkApprovalContext")
        ):
            await peer.send(id=rid, result={"decision": "decline"})
            return
        args["workdir"] = str(peer.cwd)
        meta = dict(
            approval_id=key,
            call_id=item_id,
            name=_APPROVALS[method],
            args=args,
            decline_feedback=False,
        )
        peer.pending[rid] = Pending(key, item_id, future, [])
        peer.active.pending_approvals[key] = future
        peer.active.pending_approval_meta[key] = meta
        peer.publish("tool.approval_required", **meta)
    else:
        questions = p.get("questions") or []
        # The shared inbox is not a secret-entry channel.
        if (
            not peer.allow_questions
            or not current
            or not questions
            or any(q.get("isSecret") for q in questions)
        ):
            await peer.send(id=rid, result={"answers": {}})
            return
        qids = [q["id"] for q in questions]
        if len(set(qids)) != len(qids):
            raise ValueError("Codex sent duplicate question identifiers")
        meta = dict(
            question_id=key,
            call_id=item_id,
            questions=[
                {
                    "question": q["question"],
                    "options": q.get("options") or [],
                    "header": q.get("header", ""),
                    "multi_select": False,
                }
                for q in questions
            ],
        )
        peer.pending[rid] = Pending(key, item_id, future, qids)
        peer.active.pending_questions[key] = future
        peer.active.pending_question_meta[key] = meta
        peer.publish("tool.question_required", **meta)
