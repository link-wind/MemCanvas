"""Local account management. Project executable overrides are never launched here."""

from fastapi import APIRouter, HTTPException, Response

from ..coding.accounts import account_summary
from ..coding.driver import get_dialect
from ..coding.instances import (
    CreateInstance,
    ProviderInstance,
    ProviderInstanceId,
    Registry,
    RenameInstance,
)
from ..coding.provider_login import login, signing_in
from ..contracts.sessions import AgentAccount


def router(state):
    api = APIRouter(prefix="/api/coding-agents/instances")

    @api.get("")
    def instances() -> list[ProviderInstance]:
        return Registry(state).list()

    @api.post("")
    def create(req: CreateInstance) -> ProviderInstance:
        return Registry(state).change(f"{req.driver_id}:{req.slug}", req)

    @api.patch("/{instance_id}")
    def rename(instance_id: ProviderInstanceId, req: RenameInstance) -> ProviderInstance:
        return Registry(state).change(instance_id, req)

    @api.delete("/{instance_id}", status_code=204)
    async def delete(instance_id: ProviderInstanceId):
        manager = state.run_manager
        if signing_in(instance_id) or any(
            not run.done and run.provider_instance_id == instance_id
            for run in manager._active.values()
        ):
            raise HTTPException(409, "This account is still in use")
        Registry(state).change(instance_id, None)
        manager.catalog.forget_instance(instance_id)

    def resolve(instance_id):
        return Registry(state).bind(get_dialect(instance_id.partition(":")[0]), instance_id)

    @api.get("/{instance_id}/account")
    async def account(instance_id: ProviderInstanceId, response: Response) -> AgentAccount:
        response.headers["Cache-Control"] = "no-store"
        driver = resolve(instance_id)
        return await account_summary(
            driver.id, state.coding_preferences().cli_overrides, adapter=driver
        )

    @api.post("/{instance_id}/login")
    async def sign_in(instance_id: ProviderInstanceId, response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "no-store"
        driver = resolve(instance_id)
        if driver.id in state.coding_preferences().cli_overrides:
            raise HTTPException(422, "Sign in to custom CLIs in your terminal")
        return {"url": await login(driver)}

    return api
