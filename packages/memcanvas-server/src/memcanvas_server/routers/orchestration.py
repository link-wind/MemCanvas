from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter

from memcanvas_server.contracts import modules
from memcanvas_server.orchestration.automation import (
    CreateAutomationRuleRequest,
    UpdateAutomationRuleRequest,
)
from memcanvas_server.orchestration.automation import create_rule as create_automation_rule
from memcanvas_server.orchestration.automation import (
    list_rule_results as list_automation_rule_results,
)
from memcanvas_server.orchestration.automation import list_rules as list_automation_rules
from memcanvas_server.orchestration.automation import update_rule as update_automation_rule
from memcanvas_server.orchestration.coordinator import Coordinator
from memcanvas_server.orchestration.routes import router as task_router
from memcanvas_server.state import ServerState


def router(
    state: ServerState, coordinator: Coordinator, workspace_change_lock: asyncio.Lock
) -> APIRouter:
    api = APIRouter()
    api.include_router(task_router(state, coordinator, workspace_change_lock))

    @api.get(
        "/api/canvases/{canvas_id}/automation-rules",
        response_model=None,
        responses={200: {"model": list[modules.AutomationRuleRecord]}},
    )
    def api_list_automation_rules(canvas_id: str) -> list[dict[str, Any]]:
        return list_automation_rules(state, canvas_id)

    @api.post(
        "/api/canvases/{canvas_id}/automation-rules",
        response_model=None,
        responses={200: {"model": modules.AutomationRuleRecord}},
    )
    async def api_create_automation_rule(
        canvas_id: str, req: CreateAutomationRuleRequest
    ) -> dict[str, Any]:
        async with workspace_change_lock:
            return create_automation_rule(state, canvas_id, req)

    @api.patch(
        "/api/automation-rules/{rule_id}",
        response_model=None,
        responses={200: {"model": modules.AutomationRuleRecord}},
    )
    async def api_update_automation_rule(
        rule_id: str, req: UpdateAutomationRuleRequest
    ) -> dict[str, Any]:
        async with workspace_change_lock:
            return update_automation_rule(state, rule_id, req)

    @api.get(
        "/api/automation-rules/{rule_id}/results",
        response_model=None,
        responses={200: {"model": list[modules.AutomationResultRecord]}},
    )
    def api_list_automation_rule_results(rule_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return list_automation_rule_results(state, rule_id, limit=limit)

    return api
