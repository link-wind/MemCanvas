from __future__ import annotations

import asyncio
import json
from typing import Any

from ..account_utils import _label
from ..driver import AgentDriver, DriverCapabilities
from .claude_session import ClaudeSession


async def _claude(process: asyncio.subprocess.Process) -> dict[str, Any]:
    assert process.stdout
    async with asyncio.timeout(6):
        data = bytearray()
        while chunk := await process.stdout.read(8192):
            data.extend(chunk)
            if len(data) > 65536:
                return {"status": "unavailable"}
        info = json.loads(data)
    if not isinstance(info, dict) or not isinstance(info.get("loggedIn"), bool):
        return {"status": "unavailable"}
    if not info["loggedIn"]:
        return {"status": "signed_out"}
    return {
        "status": "signed_in",
        "email": _label(info.get("email")),
        "plan": _label(info.get("subscriptionType")),
    }


class ClaudeCodeAdapter(AgentDriver):
    capabilities = DriverCapabilities(
        effort_transports=("stream-json",),
        approvals=True,
        questions=True,
        steering=True,
        context_usage=True,
        native_resume=True,
        account_probe=True,
        folder_read_only=True,
        writable_modes=("ask", "auto"),
    )
    id = "claude"
    name = "Claude Code"
    description = "Interactive Claude Code with headless fallback."
    supports_model_override = True
    supports_dangerous_auto = True

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        permission = {"read-only": "plan", "ask": "default", "auto": "acceptEdits"}[mode]
        argv = [
            *base,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            permission,
        ]
        if dangerous:
            argv.append("--dangerously-skip-permissions")
        if model:
            argv.extend(["--model", model])
        if resume:
            argv.extend(["--resume", resume])
        return argv, prompt

    control_session = ClaudeSession
    account_args = ("auth", "status", "--json")
    probe_account = staticmethod(_claude)

    def planner_args(self, model):
        args = [
            "-p",
            "--output-format",
            "text",
            "--no-session-persistence",
            "--tools",
            "",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--disable-slash-commands",
            "--permission-mode",
            "plan",
        ]
        if model:
            args.extend(["--model", model])
        return args
