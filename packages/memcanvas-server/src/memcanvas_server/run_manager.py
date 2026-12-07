"""Async agent run lifecycle manager supporting SSE streaming, cancellation, and HITL gates."""

from __future__ import annotations

import asyncio
import base64
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from memcanvas.backends import MemCanvasBackend
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime import (
    INTERACTIVE_SYSTEM_PROMPT,
    AgentEvent,
    AsyncAgentRuntime,
    ChatMessage,
    ComposableBackend,
    HITLDecision,
    ImageAttachmentInput,
    LLMProvider,
    TaskState,
    ToolCall,
    UserQuestionResponse,
    build_epistemic_canvas_tools,
    get_skill,
)
from memcanvas.storage.run_repo import AgentRunRecord, AgentSessionRecord, AgentSpanRecord

from memcanvas_server.coding.adapters import (
    CodingAgentId,
    CodingTransport,
    PermissionMode,
    get_coding_adapter,
    resolve_coding_transport,
)
from memcanvas_server.coding.checkout import lock_repository, prepare_execution_env
from memcanvas_server.coding.packet import build_coding_task_packet
from memcanvas_server.coding.runner import stream_coding_run
from memcanvas_server.memory import read_workspace_memory
from memcanvas_server.toolsets import build_desktop_acquisition_tools

_VISION_MIME_BY_SUFFIX: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_MAX_VISION_IMAGE_BYTES = 2 * 1024 * 1024
_MAX_VISION_IMAGES = 4

if TYPE_CHECKING:
    from memcanvas_server.state import ServerState


@dataclass
class ActiveRun:
    run_id: str
    canvas_id: str
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    pending_approvals: dict[str, asyncio.Future[HITLDecision]] = field(default_factory=dict)
    pending_approval_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    pending_questions: dict[str, asyncio.Future[UserQuestionResponse]] = field(
        default_factory=dict
    )
    pending_question_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    subscribers: set[asyncio.Queue[tuple[int, AgentEvent] | None]] = field(default_factory=set)
    event_log: list[tuple[int, AgentEvent]] = field(default_factory=list)
    next_seq: int = 0
    auto_approve_rest: bool = False
    done: bool = False
    is_coding: bool = False
    task: asyncio.Task[None] | None = None


def _format_run_action_notes(rec: AgentRunRecord) -> list[str]:
    notes: list[str] = []
    for st in rec.traces:
        for tc in st.get("tool_calls") or []:
            name = str(tc.get("name") or "")
            summary = tc.get("summary") or {}
            if not tc.get("ok"):
                err = str(tc.get("error") or "")
                if "HITL rejected" in err:
                    notes.append(f"Rejected {name}: {err[:140]}")
                continue
            if name == "ask_user" and isinstance(summary.get("answers"), list):
                for ans in summary["answers"]:
                    if isinstance(ans, dict):
                        q = str(ans.get("question") or "")
                        sel = ", ".join(str(x) for x in (ans.get("selected") or []))
                        other = str(ans.get("other_text") or "").strip()
                        choice = f"{sel}{' / ' + other if other else ''}".strip(" /")
                        if q or choice:
                            notes.append(f"Q: {q} -> User chose: {choice or 'skipped'}")
            elif name == "create_canvas" and summary.get("canvas_id"):
                notes.append(
                    f"Created sub-canvas {summary['canvas_id']} ({summary.get('title', '')})"
                )
            elif name == "pack_canvas" and summary.get("capsule_id"):
                notes.append(
                    f"Packed canvas {summary.get('canvas_id', '')} -> "
                    f"capsule {summary['capsule_id']}"
                )
            elif name == "import_capsule" and summary.get("capsule_id"):
                notes.append(
                    f"Imported capsule {summary['capsule_id']} "
                    f"as node {summary.get('node_id', '')}"
                )
            elif name == "remember_preference":
                args = tc.get("args") or {}
                if args.get("note"):
                    notes.append(f"Saved workspace rule: {str(args['note'])[:120]}")
    return notes


def _compact_runs_deterministically(
    existing_summary: str,
    runs_to_compact: list[AgentRunRecord],
    *,
    max_chars: int = 2400,
) -> str:
    """Codex-style state-preserving compaction retaining options, choices, rejections & IDs."""
    bullets: list[str] = []
    if existing_summary.strip():
        bullets.append(existing_summary.strip())

    for rec in runs_to_compact:
        lines: list[str] = [
            f"- Turn ({rec.created_at[:19]}): User asked: {rec.prompt.strip()[:180]}"
        ]
        for note in _format_run_action_notes(rec)[:5]:
            lines.append(f"  - {note}")
        ans = rec.final_answer.strip()
        if ans:
            # Keep structured headings / option bullets first so proposed options survive compaction
            key_lines = [
                ln.strip()
                for ln in ans.splitlines()
                if ln.strip()
                and (
                    ln.lstrip().startswith(("#", "-", "*", "1.", "2.", "3.", "方案"))
                    or "方案" in ln
                )
            ]
            condensed = " | ".join(key_lines[:5]) if key_lines else ans.splitlines()[0]
            lines.append(f"  - Agent output: {condensed[:360]}")
        bullets.append("\n".join(lines))

    merged = "\n".join(bullets)
    if len(merged) <= max_chars:
        return merged
    # Preserve the header/newest turns if total exceeds max_chars
    return merged[-max_chars:].lstrip()


def _resolve_or_create_session(
    ws: Any,
    canvas_id: str,
    *,
    session_id: str | None,
    history_since: str | None,
    prompt: str,
) -> AgentSessionRecord:
    if session_id:
        try:
            sess = ws.runs.get_session(session_id)
            if sess.canvas_id == canvas_id:
                return sess
        except Exception:
            pass

    if not history_since:
        existing = ws.runs.list_sessions(canvas_id, limit=1)
        if existing:
            return existing[0]

    new_id = session_id or f"sess_{uuid.uuid4().hex[:10]}"
    return ws.runs.create_session(new_id, canvas_id, title=prompt.strip()[:60])


def _build_session_conversation_history(
    ws: Any,
    canvas_id: str,
    session: AgentSessionRecord | None,
    *,
    include_history: bool,
    history_since: str | None,
    recent_keep: int = 3,
    session_token_budget: int = 4200,
) -> list[ChatMessage]:
    """Reconstruct compacted summary + recent verbatim turns for Codex/dsh-style continuity."""
    if not include_history:
        return []

    raw_runs = (
        ws.runs.list_runs(canvas_id, limit=25, session_id=session.id)
        if session is not None
        else []
    )
    # Backward-compatible fallback for legacy runs created before agent_sessions existed
    if not raw_runs:
        raw_runs = [
            r for r in ws.runs.list_runs(canvas_id, limit=12) if r.session_id is None
        ]

    chronological: list[AgentRunRecord] = []
    for rec in reversed(raw_runs):
        if rec.status not in {"completed", "cancelled"}:
            continue
        if history_since and rec.created_at < history_since:
            continue
        if not rec.final_answer.strip() and not rec.traces:
            continue
        chronological.append(rec)

    compacted_summary = session.compacted_summary.strip() if session else ""
    if session and session.compacted_until_run_id:
        until_idx = next(
            (i for i, r in enumerate(chronological) if r.id == session.compacted_until_run_id),
            -1,
        )
        if until_idx >= 0:
            chronological = chronological[until_idx + 1 :]

    # If uncompacted turns exceed recent_keep or token budget, compact older ones incrementally
    def _estimate_rec_tokens(rec: AgentRunRecord) -> int:
        return estimate_tokens(rec.prompt[:1500]) + estimate_tokens(rec.final_answer[:2800]) + 60

    split_idx = max(0, len(chronological) - recent_keep)
    while (
        split_idx < len(chronological) - 1
        and sum(_estimate_rec_tokens(r) for r in chronological[split_idx:]) > session_token_budget
    ):
        split_idx += 1

    if split_idx > 0 and session is not None:
        to_compact = chronological[:split_idx]
        compacted_summary = _compact_runs_deterministically(compacted_summary, to_compact)
        ws.runs.update_session(
            session.id,
            compacted_summary=compacted_summary,
            compacted_until_run_id=to_compact[-1].id,
        )
        chronological = chronological[split_idx:]
    elif split_idx > 0:
        to_compact = chronological[:split_idx]
        compacted_summary = _compact_runs_deterministically(compacted_summary, to_compact)
        chronological = chronological[split_idx:]

    messages: list[ChatMessage] = []
    if compacted_summary:
        messages.append(
            ChatMessage(
                role="system",
                content=f"## Compacted Earlier Conversation Summary\n{compacted_summary}",
            )
        )

    for rec in chronological:
        prompt_text = rec.prompt.strip()
        if not prompt_text:
            continue
        messages.append(ChatMessage(role="user", content=prompt_text[:1500]))

        parts: list[str] = []
        action_notes = _format_run_action_notes(rec)
        if action_notes:
            parts.append("[Prior Turn Actions]\n" + "\n".join(action_notes[:8]))
        if rec.final_answer.strip():
            parts.append(rec.final_answer.strip()[:2800])
        elif action_notes:
            parts.append("(Executed tools without additional text response.)")
        else:
            parts.append("(Previous turn ended before generating text.)")

        messages.append(ChatMessage(role="assistant", content="\n\n".join(parts)))
    return messages


def _collect_vision_images(
    ws: Any,
    workspace_dir: Path,
    canvas_id: str,
    focused_node_id: str | None,
) -> list[ImageAttachmentInput]:
    """Load bounded raster image attachments from focused/pinned nodes under artifacts/."""
    artifacts_root = (workspace_dir / "artifacts").resolve()
    if not artifacts_root.is_dir():
        return []
    pinned_ids = {
        v.node_id for v in ws.store.list_view_states(canvas_id) if v.pinned_to_context
    }
    ordered_ids: list[str] = []
    if focused_node_id:
        ordered_ids.append(focused_node_id)
    for nid in sorted(pinned_ids):
        if nid not in ordered_ids:
            ordered_ids.append(nid)
    if not ordered_ids:
        return []

    nodes_by_id = {
        n.id: n for n in ws.store.list_working_nodes(canvas_id) if n.status != "archived"
    }
    images: list[ImageAttachmentInput] = []
    seen_uris: set[str] = set()
    for nid in ordered_ids:
        node = nodes_by_id.get(nid)
        if node is None:
            continue
        for att in node.attachments:
            if len(images) >= _MAX_VISION_IMAGES:
                return images
            if att.type != "image" or not att.uri or att.uri in seen_uris:
                continue
            rel = att.uri.removeprefix("artifacts/")
            raw_path = artifacts_root / rel
            try:
                if raw_path.is_symlink():
                    continue
                resolved = raw_path.resolve()
                if not resolved.is_relative_to(artifacts_root) or not resolved.is_file():
                    continue
                mime = _VISION_MIME_BY_SUFFIX.get(resolved.suffix.lower())
                if not mime:
                    continue
                data = resolved.read_bytes()
            except OSError:
                continue
            if not data or len(data) > _MAX_VISION_IMAGE_BYTES:
                continue
            seen_uris.add(att.uri)
            images.append(
                ImageAttachmentInput(
                    mime_type=mime,
                    data_base64=base64.b64encode(data).decode("ascii"),
                    label=att.title or resolved.name,
                    source_uri=att.uri,
                )
            )
    return images


class RunManager:
    """Coordinates live async Agent runs, SSE fan-out, cancellation, and HITL approvals."""

    def __init__(self, state: ServerState) -> None:
        self._state = state
        self._active: dict[str, ActiveRun] = {}

    def start_run(
        self,
        *,
        canvas_id: str,
        actor_id: str,
        prompt: str,
        model: str,
        provider_name: str = "magpie",
        reasoning_effort: str | None = None,
        working_budget: int = 2400,
        max_steps: int = 32,
        query: str | None = None,
        permission_mode: str = "auto",
        require_approval_for: list[str] | None = None,
        skill_id: str | None = None,
        json_mode: bool = False,
        include_history: bool = True,
        history_since: str | None = None,
        session_id: str | None = None,
        focused_node_id: str | None = None,
        enable_vision: bool = True,
        provider_override: LLMProvider | None = None,
    ) -> str:
        ws = self._state.workspace
        ws_dir = self._state.workspace_dir
        ws.store.get_canvas(canvas_id)
        ws.scope.require(actor_id, canvas_id, "read" if permission_mode == "read-only" else "write")

        active_session = _resolve_or_create_session(
            ws,
            canvas_id,
            session_id=session_id,
            history_since=history_since,
            prompt=prompt,
        )
        prior_history = _build_session_conversation_history(
            ws,
            canvas_id,
            active_session,
            include_history=include_history,
            history_since=history_since,
        )
        workspace_memory = read_workspace_memory(ws_dir)
        initial_images = (
            _collect_vision_images(ws, ws_dir, canvas_id, focused_node_id)
            if enable_vision
            else []
        )

        run_id = f"run_{uuid.uuid4().hex[:12]}"
        created_at = datetime.now(UTC).isoformat()
        ws.runs.create_run(
            AgentRunRecord(
                id=run_id,
                canvas_id=canvas_id,
                session_id=active_session.id,
                actor_id=actor_id,
                model=model,
                prompt=prompt,
                status="running",
                config={
                    "provider": provider_name,
                    "working_budget": working_budget,
                    "max_steps": max_steps,
                    "permission_mode": permission_mode,
                    "require_approval_for": list(require_approval_for or []),
                    "skill_id": skill_id,
                    "json_mode": json_mode,
                    "session_id": active_session.id,
                    "focused_node_id": focused_node_id,
                    "vision_image_count": len(initial_images),
                },
                created_at=created_at,
            )
        )
        ws.runs.update_session(
            active_session.id,
            turn_count=active_session.turn_count + 1,
        )

        active = ActiveRun(run_id=run_id, canvas_id=canvas_id)
        self._active[run_id] = active

        async def _runner() -> None:
            try:
                if provider_override is not None:
                    llm_client = provider_override
                    input_cost = output_cost = cache_cost = 0.0
                else:
                    llm_client, profile = self._state.gateway.resolve(
                        model,
                        provider_name=provider_name,
                        reasoning_effort=reasoning_effort,
                    )
                    input_cost = profile.pricing.input_per_1m
                    output_cost = profile.pricing.output_per_1m
                    cache_cost = profile.pricing.cache_read_per_1m

                backend = ComposableBackend(
                    MemCanvasBackend(ws),
                    extra_tools=[
                        *build_epistemic_canvas_tools(ws, interactive=True),
                        *build_desktop_acquisition_tools(
                            self._state, workspace=ws, workspace_dir=ws_dir
                        ),
                    ],
                    excluded_base_tools=frozenset({"upsert_node", "link_nodes", "search_memory"}),
                    read_only=(permission_mode == "read-only"),
                )
                effective_approval_tools: set[str] = set(require_approval_for or [])
                if permission_mode == "ask":
                    effective_approval_tools |= set(backend.mutating_tool_names())
                effective_system_prompt = INTERACTIVE_SYSTEM_PROMPT
                if skill_id:
                    skill = get_skill(skill_id, workspace_dir=ws_dir)
                    if skill is not None:
                        effective_system_prompt = (
                            f"{INTERACTIVE_SYSTEM_PROMPT}\n\n{skill.prompt_guidance}"
                        )
                runtime = AsyncAgentRuntime(
                    backend,
                    llm_client,
                    system_prompt=effective_system_prompt,
                    input_cost_per_1m=input_cost,
                    output_cost_per_1m=output_cost,
                    cache_read_cost_per_1m=cache_cost,
                )

                async def _approval_handler(approval_id: str, call: ToolCall) -> HITLDecision:
                    if active.auto_approve_rest:
                        return HITLDecision(
                            approval_id=approval_id,
                            approved=True,
                            approve_all_in_run=True,
                        )
                    loop = asyncio.get_running_loop()
                    fut: asyncio.Future[HITLDecision] = loop.create_future()
                    active.pending_approvals[approval_id] = fut
                    active.pending_approval_meta[approval_id] = {
                        "approval_id": approval_id,
                        "call_id": call.id,
                        "name": call.name,
                        "args": call.arguments,
                    }
                    try:
                        return await fut
                    finally:
                        active.pending_approvals.pop(approval_id, None)
                        active.pending_approval_meta.pop(approval_id, None)

                async def _question_handler(
                    question_id: str, call: ToolCall
                ) -> UserQuestionResponse:
                    loop = asyncio.get_running_loop()
                    fut: asyncio.Future[UserQuestionResponse] = loop.create_future()
                    active.pending_questions[question_id] = fut
                    active.pending_question_meta[question_id] = {
                        "question_id": question_id,
                        "call_id": call.id,
                        "questions": call.arguments.get("questions") or [],
                    }
                    try:
                        return await fut
                    finally:
                        active.pending_questions.pop(question_id, None)
                        active.pending_question_meta.pop(question_id, None)

                def _record_span(span_dict: dict[str, Any]) -> None:
                    ws.runs.record_span(AgentSpanRecord.model_validate(span_dict))

                async for event in runtime.run_task_stream(
                    run_id=run_id,
                    agent_id=actor_id,
                    task_state=TaskState(
                        task_id=run_id,
                        canvas_id=canvas_id,
                        query=query or prompt,
                        focused_node_id=focused_node_id,
                    ),
                    task_prompt=prompt,
                    initial_images=initial_images or None,
                    working_budget=working_budget,
                    max_steps=max_steps,
                    max_total_tokens=None,
                    conversation_history=prior_history,
                    workspace_memory_text=workspace_memory,
                    cancel_event=active.cancel_event,
                    require_approval_for=effective_approval_tools,
                    approval_handler=_approval_handler,
                    question_handler=_question_handler,
                    on_span=_record_span,
                    json_mode=json_mode,
                ):
                    self._dispatch(active, event)

                    if event.event_type in {"run.completed", "run.cancelled"}:
                        res = event.payload.get("result", {})
                        ws.runs.update_run(
                            run_id,
                            status="cancelled"
                            if event.event_type == "run.cancelled"
                            else "completed",
                            final_answer=str(res.get("final_answer", "")),
                            steps_taken=int(res.get("steps_taken", 0)),
                            terminated_reason=str(res.get("terminated_reason", "")),
                            cost=dict(res.get("cost") or {}),
                            traces=list(res.get("traces") or []),
                        )
                    elif event.event_type == "run.failed":
                        ws.runs.update_run(
                            run_id,
                            status="failed",
                            terminated_reason=str(event.payload.get("error", "failed")),
                        )
            except Exception as exc:
                fail_ev = AgentEvent(
                    run_id=run_id,
                    event_type="run.failed",
                    payload={"error": str(exc)},
                )
                self._dispatch(active, fail_ev)
                try:
                    ws.runs.update_run(
                        run_id,
                        status="failed",
                        terminated_reason=str(exc),
                    )
                except Exception:
                    pass
            finally:
                self._finish(active)

        active.task = asyncio.create_task(_runner(), name=f"memcanvas-agent-{run_id}")
        return run_id

    def start_coding_run(
        self,
        *,
        canvas_id: str,
        actor_id: str,
        prompt: str,
        coding_agent: CodingAgentId | None = None,
        transport: CodingTransport = "auto",
        permission_mode: PermissionMode | None = None,
        allow_dangerous_auto: bool = False,
        model: str | None = None,
        session_id: str | None = None,
        resume_session_id: str | None = None,
        focused_node_id: str | None = None,
        working_budget: int = 1600,
        auto_sync_drift: bool | None = None,
    ) -> str:
        with self._state.repo_workspace() as (ws, ws_dir):
            ws.store.get_canvas(canvas_id)
            preferences = self._state.coding_preferences()
            adapter = get_coding_adapter(
                coding_agent or preferences.preferred_coding_agent, preferences.cli_overrides
            )
            effective_transport = resolve_coding_transport(adapter, transport)
            permissions = adapter.supported_permissions(effective_transport)
            permission_mode = permission_mode or ("ask" if "ask" in permissions else "auto")
            adapter.validate_options(effective_transport, permission_mode, model)
            allow_dangerous_auto = (
                allow_dangerous_auto
                and permission_mode == "auto"
                and adapter.supports_dangerous_auto
            )
            ws.scope.require(
                actor_id, canvas_id, "read" if permission_mode == "read-only" else "write"
            )
            packet = build_coding_task_packet(
                ws, ws_dir, actor_id, canvas_id,
                prompt=prompt, focused_node_id=focused_node_id, working_budget=working_budget,
            )
            if not adapter.executable():
                raise InvalidReferenceError(f"{adapter.name} CLI is unavailable.")
            if resume_session_id and (
                not adapter.supports_resume or resume_session_id.startswith("-")
            ):
                raise InvalidReferenceError(f"Invalid external session for {adapter.name}.")
            sync_drift = (
                preferences.auto_sync_drift_after_code_run
                if auto_sync_drift is None else auto_sync_drift
            )
            session = None
            if session_id:
                try:
                    session = ws.runs.get_session(session_id)
                except NotFoundError:
                    pass
                if session is not None and session.canvas_id != canvas_id:
                    raise InvalidReferenceError("The coding session belongs to another canvas.")
            if session is None:
                session = ws.runs.create_session(
                    session_id or f"sess_{uuid.uuid4().hex[:10]}", canvas_id,
                    title=prompt.strip()[:60],
                )

            run_id = f"run_{uuid.uuid4().hex[:12]}"
            ws.runs.create_run(AgentRunRecord(
                id=run_id,
                canvas_id=canvas_id,
                session_id=session.id,
                actor_id=actor_id,
                model=model or adapter.id,
                prompt=prompt,
                config={
                    "mode": "code",
                    "coding_agent": adapter.id,
                    "transport": effective_transport,
                    "permission_mode": permission_mode,
                    "allow_dangerous_auto": allow_dangerous_auto,
                    "session_id": session.id,
                    "focused_node_id": focused_node_id,
                    "working_budget": working_budget,
                    "working_rev": packet.working_rev,
                    "packet_budget": packet.budget.model_dump(),
                    "auto_sync_drift": sync_drift,
                },
                created_at=datetime.now(UTC).isoformat(),
            ))
            ws.runs.update_session(session.id, turn_count=session.turn_count + 1)

            active = ActiveRun(run_id=run_id, canvas_id=canvas_id, is_coding=True)
            self._active[run_id] = active

        async def _runner() -> None:
            try:
                if active.cancel_event.is_set():
                    raise asyncio.CancelledError
                with lock_repository(packet.repo_root):
                    env = await asyncio.to_thread(prepare_execution_env, packet.repo_root, run_id)
                    if effective_transport == "acp":
                        argv = adapter.build_acp_command(
                            env.workdir,
                            permission_mode=permission_mode,
                            allow_dangerous_auto=allow_dangerous_auto,
                        )
                        stdin_payload = None
                    else:
                        argv, stdin_payload = adapter.build_command(
                            env.workdir, packet.rendered_prompt,
                            permission_mode=permission_mode,
                            allow_dangerous_auto=allow_dangerous_auto,
                            model=model, resume_session_id=resume_session_id,
                        )
                    stream = stream_coding_run(
                        workspace=ws, workspace_dir=ws_dir, actor_id=actor_id, packet=packet,
                        env=env, adapter=adapter, argv=argv, stdin_payload=stdin_payload,
                        auto_sync_drift=sync_drift, cancel_event=active.cancel_event,
                        on_span=ws.runs.record_span, external_session_id=resume_session_id,
                        transport=effective_transport,
                        acp_prompt=packet.rendered_prompt if effective_transport == "acp" else None,
                        permission_mode=permission_mode,
                    )
                    async with aclosing(stream):
                        async for event in stream:
                            if event.event_type in {"run.completed", "run.failed", "run.cancelled"}:
                                result = event.payload["result"]
                                ws.runs.update_run(
                                    run_id,
                                    status=event.event_type.removeprefix("run."),
                                    final_answer=result["final_answer"],
                                    steps_taken=result["steps_taken"],
                                    terminated_reason=result["terminated_reason"],
                                    cost={
                                        **result["cost"], "coding_summary": result["coding_summary"]
                                    },
                                    traces=result["traces"],
                                )
                            self._dispatch(active, event)
            except asyncio.CancelledError:
                ws.runs.update_run(run_id, status="cancelled", terminated_reason="cancelled")
                self._dispatch(active, AgentEvent(run_id=run_id, event_type="run.cancelled"))
            except Exception as exc:
                ws.runs.update_run(run_id, status="failed", terminated_reason=str(exc))
                self._dispatch(active, AgentEvent(
                    run_id=run_id, event_type="run.failed", payload={"error": str(exc)}
                ))
            finally:
                self._finish(active)

        active.task = asyncio.create_task(_runner(), name=f"memcanvas-coding-{run_id}")
        return run_id

    def _finish(self, active: ActiveRun) -> None:
        active.done = True
        for queue in list(active.subscribers):
            queue.put_nowait(None)
        active.event_log = [
            (seq, event) for seq, event in active.event_log if event.event_type != "llm.delta"
        ]
        self._prune_completed_runs()

    def _prune_completed_runs(self, max_retained: int = 32) -> None:
        completed = [
            rid
            for rid, run in self._active.items()
            if run.done and not run.subscribers
        ]
        if len(completed) <= max_retained:
            return
        for rid in completed[:-max_retained]:
            self._active.pop(rid, None)

    def _dispatch(self, active: ActiveRun, event: AgentEvent) -> None:
        active.next_seq += 1
        entry = (active.next_seq, event)
        active.event_log.append(entry)
        for q in list(active.subscribers):
            q.put_nowait(entry)
        # Mirror high-level agent lifecycle events onto the shared WebSocket hub.
        if event.event_type != "llm.delta":
            self._state.hub.publish_raw(
                {
                    "event_type": f"agent.{event.event_type}",
                    "canvas_id": active.canvas_id,
                    "payload": {"run_id": event.run_id, "step": event.step, **event.payload},
                }
            )

    async def subscribe_sse(
        self, run_id: str, *, heartbeat_seconds: float = 15.0
    ) -> AsyncIterator[AgentEvent | None]:
        """Yield AgentEvents with periodic None heartbeats so idle SSE streams stay alive."""
        active = self._active.get(run_id)
        if active is None:
            return
        queue: asyncio.Queue[tuple[int, AgentEvent] | None] = asyncio.Queue()
        if not active.done:
            active.subscribers.add(queue)
        last_yielded_seq = 0
        try:
            for seq, past in list(active.event_log):
                last_yielded_seq = seq
                yield past
            if active.done:
                return
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except TimeoutError:
                    if active.done:
                        break
                    yield None
                    continue
                if item is None:
                    break
                seq, ev = item
                if seq <= last_yielded_seq:
                    continue
                last_yielded_seq = seq
                yield ev
        finally:
            active.subscribers.discard(queue)
            if active.done:
                self._prune_completed_runs()

    async def subscribe(self, run_id: str) -> AsyncIterator[AgentEvent]:
        active = self._active.get(run_id)
        if active is None:
            return
        queue: asyncio.Queue[tuple[int, AgentEvent] | None] = asyncio.Queue()
        # Subscribe BEFORE replay snapshot so concurrent events during replay are never lost.
        if not active.done:
            active.subscribers.add(queue)
        last_yielded_seq = 0
        try:
            for seq, past in list(active.event_log):
                last_yielded_seq = seq
                yield past
            if active.done:
                return
            while True:
                item = await queue.get()
                if item is None:
                    break
                seq, ev = item
                if seq <= last_yielded_seq:
                    continue
                last_yielded_seq = seq
                yield ev
        finally:
            active.subscribers.discard(queue)
            if active.done:
                self._prune_completed_runs()

    def cancel_all_runs(self, *, clear_finished: bool = False) -> int:
        cancelled = 0
        for rid, active in list(self._active.items()):
            if not active.done:
                if self.cancel_run(rid):
                    cancelled += 1
                if not active.is_coding and active.task is not None and not active.task.done():
                    active.task.get_loop().call_soon_threadsafe(active.task.cancel)
        if clear_finished:
            for rid, active in list(self._active.items()):
                if active.done or active.cancel_event.is_set():
                    self._active.pop(rid, None)
        return cancelled

    def is_run_active(self, run_id: str) -> bool:
        active = self._active.get(run_id)
        return active is not None and not active.done

    async def stop_coding_runs(self) -> None:
        tasks = []
        for active in list(self._active.values()):
            if active.is_coding and not active.done and active.task is not None:
                self.cancel_run(active.run_id)
                tasks.append(active.task)
        await asyncio.gather(*tasks, return_exceptions=True)

    async def stop_workspace_runs(self) -> None:
        await self.stop_coding_runs()
        tasks = [
            active.task for active in self._active.values()
            if not active.done and active.task is not None
        ]
        self.cancel_all_runs()
        await asyncio.gather(*tasks, return_exceptions=True)

    def cancel_run(self, run_id: str) -> bool:
        active = self._active.get(run_id)
        if active is None or active.done:
            return False
        if active.task is not None and active.is_coding:
            active.task.get_loop().call_soon_threadsafe(active.cancel_event.set)
        else:
            active.cancel_event.set()
        for fut in list(active.pending_approvals.values()):
            if not fut.done():
                fut.cancel()
        for qfut in list(active.pending_questions.values()):
            if not qfut.done():
                qfut.cancel()
        return True

    def resolve_approval(
        self,
        run_id: str,
        approval_id: str,
        *,
        approved: bool,
        reason: str = "",
        approve_all_in_run: bool = False,
    ) -> bool:
        active = self._active.get(run_id)
        if active is None:
            return False
        fut = active.pending_approvals.get(approval_id)
        if fut is None or fut.done():
            return False
        if approved and approve_all_in_run:
            active.auto_approve_rest = True
        fut.set_result(
            HITLDecision(
                approval_id=approval_id,
                approved=approved,
                reason=reason,
                approve_all_in_run=approve_all_in_run,
            )
        )
        return True

    def pending_approvals(self, run_id: str) -> list[dict[str, Any]]:
        active = self._active.get(run_id)
        if active is None:
            return []
        return list(active.pending_approval_meta.values())

    def resolve_question(
        self,
        run_id: str,
        question_id: str,
        *,
        answers: list[dict[str, Any]],
        skipped: bool = False,
    ) -> bool:
        active = self._active.get(run_id)
        if active is None:
            return False
        fut = active.pending_questions.get(question_id)
        if fut is None or fut.done():
            return False
        fut.set_result(
            UserQuestionResponse(
                question_id=question_id,
                answers=answers,
                skipped=skipped,
            )
        )
        return True
