"""Read the system CLI's own account summary, without opening a chat or importing credentials."""

from __future__ import annotations

import asyncio
import os
import tempfile
from typing import Annotated, Any

from memcanvas.engine.repo_sync import checkout_environment
from pydantic import AfterValidator, Field

from .account_utils import _PROBE_ERRORS
from .adapters import get_coding_adapter
from .driver import get_dialect, list_dialects
from .runner import _terminate_group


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


async def account_summary(agent: AccountAgent, overrides: dict[str, str]) -> dict[str, Any]:
    # Merely visiting settings must never launch an executable specified by a project.
    if overrides.get(agent):
        return {"status": "custom"}
    adapter = get_coding_adapter(agent)
    if not adapter.capabilities.account_probe:
        return {"status": "unavailable"}
    executable = adapter.executable()
    if not executable:
        return {"status": "not_installed"}
    try:
        with tempfile.TemporaryDirectory(prefix="memcanvas-account-") as cwd:
            process = await asyncio.create_subprocess_exec(
                *executable,
                *adapter.account_args,
                cwd=cwd,
                env=adapter.process_env(checkout_environment()),
                stdin=asyncio.subprocess.PIPE
                if adapter.account_stdin
                else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT
                if adapter.account_stderr
                else asyncio.subprocess.DEVNULL,
                start_new_session=os.name == "posix",
                limit=1 << 20,
            )
            try:
                return await adapter.probe_account(process)
            finally:
                if process.stdin:
                    process.stdin.close()
                if process.returncode is None:
                    await _terminate_group(process)
    except _PROBE_ERRORS:
        return {"status": "unavailable"}
