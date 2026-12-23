"""Execute an admitted run under its checkout lease and persist its terminal state."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import aclosing
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from memcanvas.runtime import AgentEvent
from memcanvas.storage.run_repo import AgentRunRecord, AgentSessionRecord, AgentSpanRecord
from memcanvas.workspace import MemCanvasWorkspace

from memcanvas_server.coding.attachments import ResolvedAttachment, codex_exec_image_args
from memcanvas_server.coding.auto_memory import capture_turn_memory
from memcanvas_server.coding.catalog.identity import catalog_identity
from memcanvas_server.coding.checkout import (
    ExecutionEnv,
    prepare_execution_env,
)
from memcanvas_server.coding.driver import AgentDriver
from memcanvas_server.coding.host_mcp import resolve_session_host_mcp
from memcanvas_server.coding.interactions import Interactions
from memcanvas_server.coding.packet import CodingTaskPacket, build_coding_task_packet
from memcanvas_server.coding.ride_along import enqueue_turn_updates
from memcanvas_server.coding.runner import stream_coding_run
from memcanvas_server.coding.worktree import check_prerequisites
from memcanvas_server.orchestration.artifacts import takeaways

from .session_runtime import ActiveRun

if TYPE_CHECKING:
    from memcanvas_server.run_manager import RunManager


async def execute_run(
    runtime: RunManager,
    active: ActiveRun,
    registered: AgentRunRecord,
    *,
    ws: MemCanvasWorkspace,
    ws_dir: Path,
    mcp_workspace: Path,
    root: Path,
    non_git: bool,
    adapter: AgentDriver,
    session: AgentSessionRecord,
    model: str | None,
    direct_packet: CodingTaskPacket | None,
    bot_persona: str = "",
    rules,
    history,
    resolved_attachments: list[ResolvedAttachment] = (),  # type: ignore[assignment]
    attachments_section: str = "",
    resume_session_id: str | None,
    replay_prompt: str | None,
    create_worktree,
) -> None:
    run_id, canvas_id = active.run_id, active.canvas_id
    actor_id, prompt = registered.actor_id, registered.prompt
    artifact_seed = registered.artifacts
    follow_up_of_attempt_id = registered.follow_up_of_attempt_id
    config = registered.config
    effective_transport = config["transport"]
    permission_mode = config["permission_mode"]
    allow_dangerous_auto = config["allow_dangerous_auto"]
    focused_node_id = config["focused_node_id"]
    working_budget = config["working_budget"]
    sync_drift = config["auto_sync_drift"]
    execution_location = config["execution_location"]
    isolated = execution_location == "worktree"
    try:
        if active.cancel_event.is_set():
            raise asyncio.CancelledError
        async with runtime.repository(
            active,
            root,
            direct=not isolated and not non_git,
            follow_up=bool(follow_up_of_attempt_id),
        ):
            if isolated:
                env = await asyncio.to_thread(create_worktree, ws, ws_dir, root, run_id)
                packet = await asyncio.to_thread(
                    build_coding_task_packet,
                    ws,
                    ws_dir,
                    actor_id,
                    canvas_id,
                    prompt=prompt,
                    bot_persona=bot_persona,
                    ambient_rules=rules,
                    conversation_history=history,
                    attachments_section=attachments_section,
                    focused_node_id=focused_node_id,
                    working_budget=working_budget,
                    workdir=env.workdir,
                    read_only=permission_mode == "read-only",
                )
                ws.runs.update_run(
                    run_id,
                    config={
                        **registered.config,
                        "working_rev": packet.working_rev,
                        "packet_budget": packet.budget.model_dump(),
                    },
                )
            else:
                if artifact_seed:
                    await asyncio.to_thread(check_prerequisites, root, artifact_seed)
                assert direct_packet is not None
                packet = direct_packet
                env = (
                    ExecutionEnv(repo_root=root, run_id=run_id, folder_only=True)
                    if non_git
                    else await asyncio.to_thread(
                        prepare_execution_env,
                        root,
                        run_id,
                        capture_dirty=permission_mode != "read-only",
                    )
                )
            # Keep subsequent questions on the worker's original mapping,
            # even when a replay creates a fresh thread in the bound repo.
            checkout = env.checkout_id
            if follow_up_of_attempt_id:
                checkout = ws.coordination.get("plan_item_attempts", follow_up_of_attempt_id)[
                    "checkout_id"
                ]
            key = json.dumps([adapter.id, str(root), checkout])

            def remember_thread(external: str) -> None:
                if external and session.external_session.get(key) != external:
                    session.external_session[key] = external
                    ws.runs.update_session(
                        session.id, external_session=dict(session.external_session)
                    )

            def on_peer_event(event: AgentEvent) -> None:
                if event.event_type == "coding.turn_ready" and active.turn:
                    remember_thread(active.turn.thread_id)
                if event.event_type == "tool.interaction_resolved" and event.payload.get("reason"):
                    # The live SSE replay is bounded. Keep feedback in the local run trace.
                    ws.runs.record_span(
                        AgentSpanRecord(
                            id=uuid4().hex,
                            run_id=run_id,
                            step=event.step,
                            span_type="interaction",
                            name=event.event_type,
                            started_at=event.timestamp,
                            attributes=event.payload,
                        )
                    )
                runtime._dispatch(active, event)

            interactions = Interactions(
                active, on_peer_event, follow_up=bool(follow_up_of_attempt_id)
            )

            workspace_id = runtime._state.workspace_dir
            project_id = runtime._state.canvas_project(canvas_id)
            identity = (
                catalog_identity(adapter)
                if adapter.cli_override is None and adapter.id in ("gemini", "agy", "claude")
                else None
            )

            def record_models(frame):
                runtime.catalog.record_live_models(
                    adapter,
                    frame,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    transport=effective_transport,
                    identity=identity,
                )

            async def execute(packet, resume):
                if effective_transport == "app-server":
                    argv = adapter.start_peer(
                        active,
                        on_peer_event,
                        location=execution_location,
                        follow_up=bool(follow_up_of_attempt_id),
                    )
                    stdin_payload = None
                elif effective_transport == "acp":
                    argv = adapter.build_acp_command(
                        env.workdir,
                        permission_mode=permission_mode,
                        allow_dangerous_auto=allow_dangerous_auto,
                        **adapter.acp_launch_options(model, resume),
                    )
                    stdin_payload = None
                else:
                    if adapter.control_session:
                        active.claude = adapter.control_session(
                            interactions, execution_location, record_models
                        )
                    argv, stdin_payload = adapter.build_command(
                        env.workdir,
                        packet.rendered_prompt,
                        permission_mode=permission_mode,
                        allow_dangerous_auto=allow_dangerous_auto,
                        model=model,
                        resume_session_id=resume,
                    )
                    if adapter.id == "codex" and resolved_attachments:
                        images = codex_exec_image_args(list(resolved_attachments))
                        argv = [*argv[:-1], *images, argv[-1]]
                if non_git and effective_transport == "stream-json":
                    argv = adapter.folder_command(argv)
                # Project metadata may be private to a repo. The MCP must open the shared DB.
                host_mcp = resolve_session_host_mcp(adapter.id, mcp_workspace, env.workdir)
                stream = stream_coding_run(
                    host_mcp=host_mcp,
                    on_mcp=lambda: runtime.host_mcp.record(session.id, canvas_id, host_mcp),
                    workspace=ws,
                    workspace_dir=ws_dir,
                    actor_id=actor_id,
                    packet=packet,
                    env=env,
                    adapter=adapter,
                    argv=argv,
                    stdin_payload=stdin_payload,
                    auto_sync_drift=sync_drift,
                    cancel_event=active.cancel_event,
                    on_process=active.attach_process,
                    on_span=ws.runs.record_span,
                    external_session_id=resume,
                    transport=effective_transport,
                    reasoning_effort=config["reasoning_effort"],
                    codex=active.codex,
                    claude=active.claude,
                    interactions=interactions,
                    record_models=record_models,
                    model=model,
                    acp_prompt=packet.rendered_prompt if effective_transport == "acp" else None,
                    permission_mode=permission_mode,
                    attachments=list(resolved_attachments),
                )
                async with aclosing(stream):
                    async for event in stream:
                        if event.event_type in {"run.completed", "run.failed", "run.cancelled"}:
                            result = event.payload["result"]
                            if (
                                resume
                                and replay_prompt
                                and event.event_type == "run.failed"
                                and not active.cancel_event.is_set()
                                and not result["final_answer"]
                                and not (active.turn and active.turn.turn_id)
                                and not result["cost"].get("tool_calls")
                            ):
                                return False
                            active.diff_baselines = {
                                path: env.before_text[path]
                                for path in result["coding_summary"].get("changed_files", [])
                                if path in env.before_text
                            }
                            if (
                                event.event_type == "run.completed"
                                and not (artifact_seed or {}).get("coordination_attempt_id")
                                and not follow_up_of_attempt_id
                            ):
                                try:
                                    summary = result["coding_summary"]
                                    summary["memory_updates"] = await asyncio.to_thread(
                                        capture_turn_memory, ws, ws_dir, canvas_id=canvas_id,
                                        actor_id=actor_id, run_id=run_id, prompt=prompt,
                                        final_answer=result["final_answer"],
                                        changed_files=summary.get("changed_files", []),
                                    )
                                except Exception:
                                    logging.getLogger(__name__).exception("Memory capture failed")
                            try:
                                completed = event.event_type == "run.completed"
                                enqueue_turn_updates(
                                    ws, canvas_id, session.id, result["coding_summary"],
                                    active.coordination_task_id if completed else None,
                                    result["final_answer"],
                                )
                            except Exception:
                                logging.getLogger(__name__).exception("Turn deltas failed")
                            external = result["coding_summary"].get("external_session_id")
                            if external:
                                remember_thread(external)
                            ws.runs.update_run(
                                run_id,
                                status=event.event_type.removeprefix("run."),
                                artifacts=takeaways(artifact_seed, result),
                                final_answer=result["final_answer"],
                                steps_taken=result["steps_taken"],
                                terminated_reason=result["terminated_reason"],
                                cost={
                                    **result["cost"],
                                    "coding_summary": result["coding_summary"],
                                },
                                traces=result["traces"],
                            )
                            if result["coding_summary"].get("memory_updates") and hasattr(
                                runtime._state, "hub"
                            ):
                                try:
                                    for name in ("bot.updated", "memory.auto_updated"):
                                        runtime._state.hub.publish_raw({
                                            "event_type": name, "canvas_id": canvas_id,
                                            "payload": {"run_id": run_id},
                                        })
                                except Exception:
                                    logging.getLogger(__name__).exception("Memory refresh failed")
                        runtime._dispatch(active, event)
                return True

            if not await execute(packet, resume_session_id):
                # A rejected/expired native resume is not a failed delivery.
                # Keep the run ID, suppress the intermediate terminal event,
                # and start a fresh read-only process with the frozen context.
                assert replay_prompt and follow_up_of_attempt_id
                with ws.store.transaction() as db:
                    db.execute(
                        """UPDATE coordination_events SET payload_json=
                        json_set(payload_json,'$.resume_mode','hydrated_replay')
                        WHERE attempt_id=? AND message_type='follow_up'
                        AND json_extract(payload_json,'$.follow_up_run_id')=?""",
                        (follow_up_of_attempt_id, run_id),
                    )
                replay = build_coding_task_packet(
                    ws,
                    ws_dir,
                    actor_id,
                    canvas_id,
                    prompt=replay_prompt,
                    bot_persona=bot_persona,
                    ambient_rules=rules,
                    conversation_history=history,
                    working_budget=working_budget,
                    read_only=True,
                    read_only_folder=root if non_git else None,
                )
                await execute(replay, None)
    except asyncio.CancelledError:
        ws.runs.update_run(run_id, status="cancelled", terminated_reason="cancelled")
        runtime._dispatch(active, AgentEvent(run_id=run_id, event_type="run.cancelled"))
    except Exception as exc:
        ws.runs.update_run(run_id, status="failed", terminated_reason=str(exc))
        runtime._dispatch(
            active,
            AgentEvent(run_id=run_id, event_type="run.failed", payload={"error": str(exc)}),
        )
    finally:
        active.codex = None
        active.claude = None
        try:
            run_rec = ws.runs.get_run(run_id)
            if run_rec.checkout_id:
                ws.runs.release_checkout_lease(run_rec.checkout_id, run_id=run_id)
        except Exception:
            pass
        runtime._finish(active)
