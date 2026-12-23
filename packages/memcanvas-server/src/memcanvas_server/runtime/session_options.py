"""Apply persisted composer choices to the current session."""

from ..coding.instances import Registry


def patch_session_options(state, sid, req):
    ws = state.workspace
    values = req.model_dump(exclude_none=True)
    current = ws.runs.get_session(sid).executor
    if "provider_instance_id" in req.model_fields_set:
        values["provider_instance_id"] = Registry(state).validate(
            req.executor or current, req.provider_instance_id
        )
    if req.executor and req.executor != current:
        prefs = state.coding_preferences()
        values.setdefault("model", prefs.last_used_models.get(req.executor, ""))
        values.setdefault("reasoning_effort", prefs.last_used_efforts.get(req.executor, ""))
    if "reasoning_effort" in req.model_fields_set:
        values["reasoning_effort"] = req.reasoning_effort or ""
    session = ws.runs.update_session(sid, **values)
    if req.executor or (req.model or "").strip() or (req.reasoning_effort or "").strip():
        agent = req.executor or session.executor
        if agent == "builtin":
            prefs = state.coding_preferences()
            agent = prefs.last_used_agent or prefs.preferred_coding_agent
        state.record_last_used_model(agent, model=req.model, effort=req.reasoning_effort)
    return session.model_dump()
