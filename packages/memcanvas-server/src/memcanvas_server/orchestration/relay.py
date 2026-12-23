"""Deterministic restatement of confirmed rules. Never grant permissions here."""

import re
from pathlib import PurePosixPath
from typing import Annotated

from pydantic import Field

from . import inbox
from .drafting import Strict
from .handoff import digest, redact
from .tasks import conflict, editable, task_for

Identifier = Annotated[str, Field(min_length=1, max_length=256)]


class Relay(Strict):
    item_id: Identifier
    attempt_id: Identifier
    plan_revision: int = Field(ge=1)
    question: str = Field(min_length=1, max_length=8000)
    run_id: Identifier | None = None
    question_id: Identifier | None = None
    requested_paths: list[Annotated[str, Field(min_length=1, max_length=1024)]] = Field(
        default_factory=list, max_length=64
    )
    action_kind: Identifier = "question"
    # Caller hints are never an authority. Only the stored revision may supply a rule.
    confirmed_rules: list[Annotated[str, Field(max_length=8000)]] = Field(
        default_factory=list, max_length=64
    )
    idempotency_key: Identifier | None = None


_RISK = re.compile(
    r"[/\\]|\.\.|权限|授权|提权|允许|批准|审批|写入|修改|删除|访问|读取|越界|合入|合并|"
    r"推送|发布|部署|上传|发送|调用|联网|外部|采纳|记忆|保存|执行|运行|提交|"
    r"写|读文件|改动|变更文件|新建|创建|下载|付款|转账|支付|邮件|通知|同步|安装|密钥|"
    r"重置|放行|开通|解锁|放宽|跳过|越权|远程|分支|仓库|授权|待定|未决定|"
    r"overwrite|modify|remove|create|download|payment|email|sync|branch|remote|"
    r"bypass|skip|share|export|checkout|rebase|cherry.pick|chmod|admin|webhook|curl|"
    r"sudo|permission|access|grant|approv|authoriz|escalat|network|external|"
    r"git\b|merge|push|publish|deploy|upload|send|memory|adopt|write|edit|delete|"
    r"execute|install|commit|secret|token|password|https?:|\b(run|read|post|fetch)\b",
    re.I,
)


def _in_scope(item, paths):
    scope = item["allowed_scope"]
    if isinstance(scope, dict):
        scope = scope.get("paths", scope.get("write_paths", []))
    if not isinstance(scope, list):
        return False
    for path in paths:
        if (
            any(c in path for c in "\\:*?[]~\x00")
            or path.startswith("/")
            or ".." in path.split("/")
        ):
            return False
        if not any(
            isinstance(root, str) and root and PurePosixPath(path).is_relative_to(root)
            for root in scope
        ):
            return False
    return True


def _statement(text):
    return " ".join(text.strip().rstrip("。.!！").split())


def _answer(repo, task, req, live):
    item = repo.get("plan_items", req.item_id)
    if (
        req.action_kind not in {"question", "clarification", "business_rule", "read"}
        or not _in_scope(item, req.requested_paths)
        or _RISK.search(req.question)
        or (
            live
            and (
                live.get("options")
                or live.get("multi_select")
                or _RISK.search(str(live.get("header", "")))
                or set(live) - {"question", "header", "options", "multi_select"}
            )
        )
    ):
        return None
    # No keyword/substring inference. Only strip question framing, never negation,
    # numeric values, subject, conditions or identifiers.
    query = _statement(req.question.rstrip("?？").removesuffix("吗"))
    query = query.replace("是否", "", 1)
    if len(query) < 4 or re.search(r"[?？]|还是|或者|是否|能否|如何|什么|\bor\b", query, re.I):
        return None
    draft = repo.draft(task, req.plan_revision)
    if draft["status"] != "confirmed":
        return None
    rules = [("goal", draft["goal"]), ("prompt", item["prompt"])]
    rules.extend(("acceptance_criteria", text) for text in item["acceptance_criteria"])
    for field, text in rules:
        for line in re.split(r"[。；;\n]", text):
            if _statement(line) == query and redact(line) == line:
                return query, "confirmed_rule", f"{draft['id']}:{item['item_key']}:{field}"

    # Pending/rejected proposals never participate, even if linked in metadata.
    matches = [
        node for node in repo.store.context_nodes(task["canvas_id"])
        if node.kind == "decision" and node.status == "active"
        and node.progress not in ("stale", "blocked") and 0 < len(node.content) <= 2000
        and query in (_statement(node.content), _statement(node.title))
    ]
    if len(matches) == 1:
        node = matches[0]
        answer = node.content.strip()
        if (
            answer
            and not _RISK.search(answer)
            and redact(answer) == answer
            and not re.search(r"[?？]", answer)
        ):
            return answer, "project_memory", f"{task['canvas_id']}@HEAD:{node.id}"
    return None


def relay(state, tid, req):
    repo = state.workspace.coordination
    manager = state.run_manager
    with repo.store.transaction():
        task = task_for(state, tid, True)
        attempt = inbox.bound(repo, task, req)
        run = attempt["run_id"]
        fingerprint = digest(
            req.model_dump(exclude={"idempotency_key", "confirmed_rules", "run_id"})
        )
        key = "relay:" + digest(req.idempotency_key or fingerprint)
        interaction = f"{run}:question:{req.question_id}" if req.question_id else None
        previous = repo.rows(
            """SELECT * FROM coordination_events WHERE task_id=? AND
            (idempotency_key=? OR (idempotency_key LIKE 'relay:%' AND
              (json_extract(payload_json,'$.live_interaction')=? OR
               (message_type='escalation' AND json_extract(payload_json,'$.request_digest')=?
                AND EXISTS (SELECT 1 FROM coordination_decisions d
                  WHERE d.id=json_extract(coordination_events.payload_json,'$.decision_id')
                  AND d.status='pending')))))""",
            tid,
            key,
            interaction,
            fingerprint,
        )
        if previous:
            if len(previous) != 1 or previous[0]["payload"].get("request_digest") != fingerprint:
                conflict("Relay key reused")
            return previous[0]

        editable(task)
        if not run or not inbox.current(repo, task, attempt) or attempt["status"] != "running":
            conflict("Expired attempt")
        live = meta = None
        if interaction:
            meta = next(
                (q for q in manager.pending_questions(run) if q["question_id"] == req.question_id),
                None,
            )
            if (
                not meta
                or len(meta["questions"]) != 1
                or meta["questions"][0]["question"] != req.question
            ):
                conflict("Live question changed")
            live = meta["questions"][0]
        answer = _answer(repo, task, req, live)
        payload = dict(
            question=req.question,
            question_id=req.question_id,
            live_interaction=interaction,
            request_digest=fingerprint,
            escalated=not answer,
            requested_paths=req.requested_paths,
            action_kind=req.action_kind,
        )
        if not answer:
            prompt = req.question
            if req.requested_paths or req.action_kind != "question":
                prompt += "\n" + req.action_kind + " · " + ", ".join(req.requested_paths)
            decision = inbox.Decision(
                item_id=req.item_id,
                attempt_id=req.attempt_id,
                run_id=run,
                plan_revision=req.plan_revision,
                prompt=prompt[:8000],
                options=(live or {}).get("options") or [],
            )
            event = inbox.create_decision(
                state, tid, decision, relay_payload=payload, interaction=interaction, event_key=key
            )
            if meta:
                meta["decision_id"] = event["payload"]["decision_id"]
            return event

        text, source, ref = answer
        payload.update(answer=text, source_kind=source, source_ref=ref)
        event = repo.event(
            task,
            "agent_qa",
            attempt,
            sender_kind="coordinator",
            sender_id=task["bot_id"],
            recipient_kind="attempt",
            recipient_id=attempt["id"],
            idempotency_key=key,
            delivery_status="delivered" if live else "pending_no_midrun_input",
            content=text,
            payload=payload,
        )
        if live and not manager.resolve_question(
            run,
            req.question_id,
            answers=[{"question": req.question, "selected": [], "other_text": text}],
        ):
            conflict("Live question expired")
        return event


def relay_live(state, run_id, meta):
    """Intercept a single worker question before publishing a human prompt."""
    questions = meta["questions"]
    if (
        len(questions) != 1
        or not isinstance(questions[0], dict)
        or questions[0].get("multi_select")
    ):
        return False  # Keep native multi-question / multi-select forms intact.
    link = state.workspace.coordination.one(
        """
        SELECT a.item_id,a.id AS attempt_id,p.task_id,p.draft_revision AS plan_revision
        FROM plan_item_attempts a JOIN orchestration_plans p ON p.id=a.plan_id
        WHERE a.run_id=? AND a.status='running'""",
        run_id,
    )
    if not link:
        return False
    tid = link.pop("task_id")
    event = relay(
        state,
        tid,
        Relay(
            **link,
            run_id=run_id,
            question_id=meta["question_id"],
            question=questions[0]["question"],
        ),
    )
    from .work_items import event_visibility

    state.hub.publish_raw(
        {
            "event_type": "task.updated",
            "canvas_id": event["canvas_id"],
            "payload": {
                "task_id": tid,
                "message_type": event.get("message_type"),
                "visibility": event_visibility(event.get("message_type")),
            },
        }
    )
    return True


def close_live(state, run_id, question_id, *, answers=None, skipped=False):
    """A withdrawal or an answer via the legacy run endpoint closes the same decision."""
    repo = state.workspace.coordination
    with repo.store.transaction():
        decision = repo.one(
            "SELECT * FROM coordination_decisions WHERE interaction_id=? AND status='pending'",
            f"{run_id}:question:{question_id}",
        )
        if not decision:
            return
        if answers is None:
            repo.update(
                "coordination_decisions",
                decision["id"],
                status="expired",
                version=decision["version"] + 1,
            )
        else:
            task = repo.get("coordination_tasks", decision["task_id"])
            attempt = repo.get("plan_item_attempts", decision["attempt_id"])
            inbox.record_resolution(
                repo,
                task,
                decision,
                attempt,
                "rejected" if skipped else "resolved",
                {"answers": answers},
            )
    state.hub.publish_raw(
        {
            "event_type": "task.updated",
            "canvas_id": decision["canvas_id"],
            "payload": {"task_id": decision["task_id"]},
        }
    )
