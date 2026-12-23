"""Read the system CLI's own account summary, without opening a chat or importing credentials."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, Field

from .account_utils import _PROBE_ERRORS
from .adapters import get_coding_adapter
from .catalog.probes.process import isolated
from .driver import get_dialect, list_dialects


def account_agents():
    return [key for key in reversed(list_dialects()) if get_dialect(key).capabilities.account_probe]


def _account_agent(value: str) -> str:
    if value not in account_agents():
        raise ValueError("Account probe unsupported")
    return value


AccountAgent = Annotated[
    str,
    AfterValidator(_account_agent),
    Field(json_schema_extra=lambda schema: schema.update(enum=account_agents())),
]


async def account_summary(
    agent: AccountAgent, overrides: dict[str, str], *, adapter=None
) -> dict[str, Any]:
    # Merely visiting settings must never launch an executable specified by a project.
    if overrides.get(agent):
        return {"status": "custom"}
    adapter = adapter or get_coding_adapter(agent)
    if not adapter.capabilities.account_probe:
        return {"status": "unavailable"}
    executable = adapter.executable()
    if not executable:
        return {"status": "not_installed"}
    try:
        async with isolated(adapter, [*executable, *adapter.account_args], account=True) as peer:
            summary = await adapter.probe_account(peer)
        if agent == "agy" and summary["status"] == "signed_in":
            from .provider_login import quota

            if usage := await quota(adapter):
                summary["usage"] = usage
        return summary
    except _PROBE_ERRORS:
        return {"status": "unavailable"}
