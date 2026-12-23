"""Bridge server state and orchestration to the session runtime."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from memcanvas.runtime import AgentEvent

from memcanvas_server.coding.catalog import AgentModelCatalog
from memcanvas_server.coding.host_mcp_tracker import HostMcpTracker
from memcanvas_server.coding.worktree import create_worktree

from .runtime.launch import launch
from .runtime.session_runtime import ActiveRun, SessionRuntime
from .runtime.turn_queue import TurnQueue

if TYPE_CHECKING:
    from memcanvas_server.state import ServerState


class RunManager(SessionRuntime):
    def __init__(self, state: ServerState) -> None:
        super().__init__()
        self._state = state
        self.catalog = AgentModelCatalog(publish=state.hub.publish_raw)
        self.host_mcp = HostMcpTracker()
        self.turn_queue = TurnQueue(state, self)

    def cancel_all_runs(self, *, clear_finished=False):
        if clear_finished:
            self.host_mcp.clear()
            self.turn_queue.clear()
        return super().cancel_all_runs(clear_finished=clear_finished)

    def _finish(self, active: ActiveRun) -> None:
        current = self._active.get(active.run_id) is active
        super()._finish(active)
        if current:
            status = "cancelled" if active.cancel_event.is_set() else active.terminal_status
            self.turn_queue.finished(active.session_id, status)

    async def stop_workspace_runs(self) -> None:
        self.turn_queue.clear()
        await super().stop_workspace_runs()
        await self.catalog.close()

    def start_coding_run(self, **options) -> str:
        return launch(self, self._state, create_worktree, **options)

    def _close_question(self, run_id: str, question_id: str, **decision) -> None:
        from .orchestration.relay import close_live

        close_live(self._state, run_id, question_id, **decision)

    def _dispatch(self, active: ActiveRun, event: AgentEvent) -> None:
        if active.coordinated and event.event_type == "tool.question_required":
            from .orchestration.relay import relay_live

            meta = active.pending_question_meta.get(event.payload.get("question_id"))
            try:
                if meta and relay_live(self._state, active.run_id, meta):
                    return
            except Exception:
                # Keep the original human interaction available on a relay failure.
                logging.getLogger(__name__).exception("Worker question relay failed")
        if active.coordinated and event.event_type == "tool.interaction_resolved":
            from .orchestration.relay import close_live

            close_live(self._state, active.run_id, event.payload.get("interaction_id"))
        if event.event_type in {"run.completed", "run.failed", "run.cancelled"}:
            active.terminal_status = event.event_type.removeprefix("run.")
        self._record_event(active, event)
        # Mirror high-level agent lifecycle events onto the shared WebSocket hub.
        if event.event_type != "llm.delta":
            self._state.hub.publish_raw(
                {
                    "event_type": f"agent.{event.event_type}",
                    "canvas_id": active.canvas_id,
                    "payload": {
                        **event.payload,
                        "run_id": event.run_id,
                        "step": event.step,
                        "session_id": active.session_id,
                        **(
                            {"task_id": active.coordination_task_id}
                            if active.coordination_task_id
                            else {}
                        ),
                    },
                }
            )

    def workspace_activity(self) -> dict[str, str]:
        """List only jobs this instance will stop when leaving its workspace."""
        ws = self._state.workspace
        activity = {}
        for run in self._active.values():
            if not run.done:
                session = ws.runs.get_session(run.session_id)
                activity[run.run_id] = session.title or run.run_id
        for row in ws.coordination.rows(
            "SELECT id, title FROM orchestration_plans "
            "WHERE plan_kind='coordination' AND status='running' AND owner_instance_id=?",
            self._state.instance_id,
        ):
            activity[row["id"]] = row["title"]
        return activity
