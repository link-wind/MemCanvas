"""Persist one terminal turn after any native fallback."""
import asyncio
import logging

from memcanvas_server.coding.auto_memory import capture_turn_memory
from memcanvas_server.coding.ride_along import enqueue_turn_updates
from memcanvas_server.orchestration.artifacts import takeaways


async def finish_turn(runtime, ws, ws_dir, active, env, registered, event):
    result = event.payload["result"]
    run_id, canvas_id = active.run_id, active.canvas_id
    actor_id, prompt = registered.actor_id, registered.prompt
    artifact_seed = registered.artifacts
    follow_up_of_attempt_id = registered.follow_up_of_attempt_id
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
            ws, canvas_id, active.session_id, result["coding_summary"],
            active.coordination_task_id if completed else None,
            result["final_answer"],
        )
    except Exception:
        logging.getLogger(__name__).exception("Turn deltas failed")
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
