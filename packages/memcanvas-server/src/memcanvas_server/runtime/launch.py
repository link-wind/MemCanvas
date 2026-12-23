"""Validate and persist a launch before scheduling its asynchronous execution."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any, Literal

from memcanvas.domain.errors import InvalidReferenceError, RunConflictError
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.storage.run_repo import AgentRunRecord

from memcanvas_server.coding import context_handoff as context
from memcanvas_server.coding.adapters import (
    CodingAgentId,
    CodingTransport,
    PermissionMode,
    get_coding_adapter,
    resolve_coding_transport,
)
from memcanvas_server.coding.attachments import (
    ComposerAttachmentRef,
    format_attachments_section,
)
from memcanvas_server.coding.bot_templates import session_persona
from memcanvas_server.coding.checkout import _is_git_root
from memcanvas_server.coding.driver import default_permission, list_dialects
from memcanvas_server.coding.instances import Registry
from memcanvas_server.coding.packet import build_coding_task_packet
from memcanvas_server.coding.ride_along import claim_ride_along
from memcanvas_server.orchestration.ambient import turn_memory

from .execution import execute_run
from .session_runtime import ActiveRun

if TYPE_CHECKING:
    from memcanvas_server.run_manager import RunManager
    from memcanvas_server.state import ServerState


class _Unset(Enum):
    INHERIT = 0


def launch(
    runtime: RunManager,
    state: ServerState,
    create_worktree,
    *,
    canvas_id: str,
    actor_id: str,
    prompt: str,
    coding_agent: CodingAgentId | None = None,
    provider_instance_id: str | None = None,
    transport: CodingTransport = "auto",
    permission_mode: PermissionMode | None = None,
    execution_location: Literal["direct", "worktree"] = "direct",
    allow_dangerous_auto: bool = False,
    model: str | None | _Unset = _Unset.INHERIT,
    reasoning_effort: str | None | _Unset = _Unset.INHERIT,
    inherit_session_options: bool = True,
    session_id: str | None = None,
    idempotency_key: str | None = None,
    artifact_seed: dict[str, Any] | None = None,
    coordination_task_id: str | None = None,
    reserved_run_id: str | None = None,
    follow_up_of_attempt_id: str | None = None,
    resume_session_id: str | None = None,
    replay_prompt: str | None = None,
    reset_context: bool = False,
    focused_node_id: str | None = None,
    working_budget: int = 1600,
    auto_sync_drift: bool | None = None,
    attachments: list[ComposerAttachmentRef | dict[str, Any]] | None = None,
) -> str:
    with state.repo_workspace() as (ws, ws_dir):
        ws.store.get_canvas(canvas_id)
        session = None
        if session_id is not None:
            with ws.store.transaction():
                if existing := ws.runs.check_launch(session_id, canvas_id, idempotency_key):
                    return existing.id
                session = ws.runs.get_session(session_id)
            if session.executor in list_dialects():
                coding_agent = coding_agent or session.executor
            elif not coding_agent:
                # A historical session never implies permission to write to the checkout.
                permission_mode = permission_mode or "read-only"
        preferences = state.coding_preferences()
        coordinated = (
            coordination_task_id or follow_up_of_attempt_id
            or (artifact_seed or {}).get("coordination_attempt_id")
        )
        use_defaults = not coordinated and inherit_session_options
        last_agent = getattr(preferences, "last_used_agent", None) if use_defaults else None
        adapter = get_coding_adapter(
            coding_agent or last_agent or preferences.preferred_coding_agent,
            preferences.cli_overrides,
        )
        inherit = (
            session
            if inherit_session_options and session and session.executor == adapter.id
            else None
        )
        adapter = Registry(state).bind(
            adapter, provider_instance_id or (inherit.provider_instance_id if inherit else None)
        )
        chosen_model = model.strip() if isinstance(model, str) else None
        chosen_effort = reasoning_effort.strip() if isinstance(reasoning_effort, str) else None
        if model is _Unset.INHERIT:
            model = inherit.model if inherit else None
            if use_defaults and session is None:
                model = getattr(preferences, "last_used_models", {}).get(adapter.id)
        if reasoning_effort is _Unset.INHERIT:
            reasoning_effort = inherit.reasoning_effort if inherit else None
            if use_defaults and session is None:
                reasoning_effort = getattr(preferences, "last_used_efforts", {}).get(adapter.id)
        model = model or None
        reasoning_effort = reasoning_effort or None
        effective_transport = resolve_coding_transport(adapter, transport)
        permissions = adapter.supported_permissions(effective_transport)
        permission_mode = permission_mode or default_permission(permissions)
        adapter.validate_options(effective_transport, permission_mode, model)
        allow_dangerous_auto = (
            allow_dangerous_auto
            and permission_mode == "auto"
            and effective_transport != "app-server"
            and adapter.supports_dangerous_auto
        )
        ws.scope.require(actor_id, canvas_id, "read" if permission_mode == "read-only" else "write")
        root = load_workspace_repo_root(ws_dir)
        isolated = execution_location == "worktree"
        non_git = root is None or not _is_git_root(root)
        if non_git:
            if (
                isolated
                or (root is None and permission_mode != "read-only")
                or not adapter.capabilities.folder_read_only
            ):
                raise InvalidReferenceError("Code Mode requires a bound Git repository.")
            if root is None:
                # Never give a CLI the sidecar working directory or the workspace database.
                if ws_dir not in runtime._scratch:
                    runtime._scratch[ws_dir] = TemporaryDirectory(prefix="memcanvas-chat-")
                root = Path(runtime._scratch[ws_dir].name).resolve()
            elif not root.is_dir():
                raise InvalidReferenceError("The bound folder is unavailable.")
        latest = None if reset_context else context.latest_turn(ws, session)
        resolved_attachments = context.carry_attachments(ws_dir, attachments, latest)
        attachments_section = format_attachments_section(resolved_attachments)
        hits, rules = turn_memory(
            ws, ws_dir, canvas_id, prompt, session, focused_node_id, artifact_seed
        )
        if not adapter.executable():
            raise InvalidReferenceError(f"{adapter.name} CLI is unavailable.")
        direct_key = json.dumps([adapter.continuation_key, str(root), None])
        if resume_session_id and not session:
            raise InvalidReferenceError("Resume requires the original MemCanvas session.")
        if isolated and resume_session_id:
            raise InvalidReferenceError("A new worktree cannot resume another checkout.")
        if reset_context:
            resume_session_id = None
        elif session and adapter.supports_resume and not isolated and not follow_up_of_attempt_id:
            saved = session.external_session.get(direct_key)
            resume_session_id = context.native_id(
                saved, latest, adapter.continuation_key, resume_session_id
            )
        if resume_session_id and (not adapter.supports_resume or resume_session_id.startswith("-")):
            raise InvalidReferenceError(f"Invalid external session for {adapter.name}.")
        run_id = reserved_run_id or f"run_{uuid.uuid4().hex[:12]}"
        handoff = (
            context.build_handoff(ws, session, adapter, resolved_attachments, run_id=run_id)
            if latest and not resume_session_id and not follow_up_of_attempt_id else None
        )
        switched = latest and not handoff and not follow_up_of_attempt_id and any(
            latest[1].config.get(k) != v
            for k, v in (("model", model), ("reasoning_effort", reasoning_effort))
        )
        bot_persona = session_persona(ws, canvas_id, session_id, root)

        def build_packet(outbound):
            return build_coding_task_packet(
                ws,
                ws_dir,
                actor_id,
                canvas_id,
                prompt=outbound,
                bot_persona=bot_persona,
                ambient_rules=rules,
                attachments_section=attachments_section,
                focused_node_id=focused_node_id,
                working_budget=working_budget,
                read_only_folder=root if non_git else None,
                read_only=permission_mode == "read-only",
            )

        deliver = bool(resume_session_id and prompt.strip() and not prompt.lstrip().startswith("/"))
        direct_packet = None if isolated or deliver else build_packet(prompt)
        sync_drift = not non_git and (
            preferences.auto_sync_drift_after_code_run
            if auto_sync_drift is None
            else auto_sync_drift
        )
        with ws.store.transaction() as db:
            if session is None:
                session = ws.runs.create_session(
                    f"sess_{uuid.uuid4().hex[:10]}",
                    canvas_id,
                    title=prompt.strip()[:60],
                    executor=adapter.id,
                    provider_instance_id=adapter.provider_instance_id,
                    model=model or "",
                    reasoning_effort=reasoning_effort,
                )
            else:
                if existing := ws.runs.check_launch(session.id, canvas_id, idempotency_key):
                    return existing.id
                if not reset_context:
                    current = ws.runs.get_session(session.id)
                    if (current.context_cleared_after_rowid != session.context_cleared_after_rowid
                            or current.external_session != session.external_session
                            or context.latest_turn(ws, current) != latest):
                        raise RunConflictError("Session history changed during launch. Retry.")
            deltas = []
            if deliver:
                deltas, prefix = claim_ride_along(db, session.id, run_id)
                direct_packet = build_packet(prefix + prompt)
                direct_packet.ride_along = deltas
            registered = ws.runs.register_run(
                AgentRunRecord(
                    id=run_id,
                    canvas_id=canvas_id,
                    session_id=session.id,
                    actor_id=actor_id,
                    idempotency_key=idempotency_key,
                    owner_instance_id=state.instance_id,
                    follow_up_of_attempt_id=follow_up_of_attempt_id,
                    artifacts=artifact_seed or {},
                    memory_hits=hits,
                    model=model or adapter.id,
                    prompt=prompt,
                    config={
                        **({"ride_along": deltas, "ride_along_count": len(deltas)}
                           if deltas else {}),
                        "mode": "code",
                        "continuation_key": adapter.continuation_key,
                        **({"model_switch": " · ".join(filter(None, (model, reasoning_effort)))
                            or adapter.name} if switched else {}),
                        **({"context_reset": True} if reset_context else {}),
                        **({"handoff": handoff.metadata} if handoff else {}),
                        "coding_agent": adapter.id,
                        "provider_instance_id": adapter.provider_instance_id,
                        "model": model,
                        "reasoning_effort": reasoning_effort,
                        "transport": effective_transport,
                        "permission_mode": permission_mode,
                        "allow_dangerous_auto": allow_dangerous_auto,
                        "session_id": session.id,
                        "focused_node_id": focused_node_id,
                        "working_budget": working_budget,
                        "execution_location": execution_location,
                        "working_rev": direct_packet.working_rev if direct_packet else None,
                        "packet_budget": (
                            direct_packet.budget.model_dump() if direct_packet else None
                        ),
                        "auto_sync_drift": sync_drift,
                        "attachments": [
                            {
                                "id": a.id,
                                "name": a.name,
                                "media_type": a.media_type,
                                "size_bytes": a.size_bytes,
                                "kind": a.kind,
                            }
                            for a in resolved_attachments
                        ],
                    },
                    created_at=datetime.now(UTC).isoformat(),
                )
            )
        if registered.id != run_id:
            return registered.id
        if (
            not coordinated and (chosen_model or chosen_effort)
            and hasattr(state, "record_last_used_model")
        ):
            # An admitted run must still be scheduled if the preferences file is read-only.
            try:
                state.record_last_used_model(adapter.id, model=chosen_model, effort=chosen_effort)
            except OSError:
                logging.getLogger(__name__).warning("Could not save model choice", exc_info=True)
        active = ActiveRun(
            capabilities=adapter.capabilities,
            provider_instance_id=adapter.provider_instance_id,
            run_id=run_id,
            canvas_id=canvas_id,
            session_id=session.id,
            coordination_task_id=coordination_task_id,
            coordinated=bool((artifact_seed or {}).get("coordination_attempt_id")),
        )
        runtime._active[run_id] = active

    task = execute_run(
        runtime,
        active,
        registered,
        ws=ws,
        ws_dir=ws_dir,
        mcp_workspace=state.workspace_dir,
        root=root,
        non_git=non_git,
        adapter=adapter,
        session=session,
        model=model,
        direct_packet=direct_packet,
        bot_persona=bot_persona,
        rules=rules,
        handoff=handoff,
        resolved_attachments=resolved_attachments,
        attachments_section=attachments_section,
        resume_session_id=resume_session_id,
        replay_prompt=replay_prompt,
        create_worktree=create_worktree,
    )
    active.task = asyncio.create_task(task, name=f"memcanvas-coding-{run_id}")
    return run_id
