from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError

from ..account_utils import _PROBE_ERRORS, _label
from ..antigravity_models import LEVELS, variant
from ..driver import AgentDriver, DriverCapabilities, PermissionMode
from ..events import NormalizedStreamEvent, _object, _session, _text

_SIGNED_IN = re.compile(r"signed in as\s+([^\s()]+)(?:\s*\(([^)]+)\))?", re.I)


class AntigravityAdapter(AgentDriver):
    capabilities = DriverCapabilities(
        native_resume=True,
        approvals=True,
        account_probe=True,
        folder_read_only=True,
        context_usage=True,
        writable_modes=("ask", "auto"),
        transports=("acp", "stream-json"),
        effort_transports=("acp", "stream-json"),
    )
    id = "agy"
    name = "Antigravity CLI"
    description = "Antigravity CLI over ACP or streaming JSON."
    supports_model_override = True
    supports_dangerous_auto = True
    acp_permissions = ("read-only", "ask", "auto")
    acp_supports_model_override = True
    account_args = ("login", "--status")
    account_stderr = True

    def process_env(self, env):
        return {
            **super().process_env(env),
            "AGY_CLI_DISABLE_AUTO_UPDATE": "true",
            "NO_BROWSER": "true",
        }

    def login_error(self, line: str) -> str | None:
        cues = (
            "please sign in",
            "not signed in",
            "authentication required",
            "antigravity.google/oauth-callback",
        )
        text = line.lower()
        if any(cue in text for cue in cues):
            return "需要登录 Antigravity CLI，请先在终端运行 agy login 完成认证。"
        return None

    async def probe_account(self, process):
        try:
            summary: dict[str, Any] = {"status": "signed_in"}
            async with asyncio.timeout(6):
                while line := await process.stdout.readline():
                    raw = line.decode(errors="replace").strip()
                    text = raw.lower()
                    if "sign in" in text or self.login_error(text):
                        return {"status": "signed_out"}
                    if match := _SIGNED_IN.search(raw):
                        if email := _label(match[1]):
                            summary["email"] = email
                        if plan := _label(match[2]):
                            summary["plan"] = plan
                return {"status": "signed_out"} if await process.process.wait() else summary
        except _PROBE_ERRORS:
            return {"status": "unavailable"}

    def acp_launch_options(self, model, resume):
        return {"model": model}

    def exec_effort(self, argv, model, reasoning_effort):
        if reasoning_effort not in LEVELS:
            return argv, None
        argv = list(argv)
        if parts := variant(model or ""):
            family, separator, level = parts
            if level == reasoning_effort:
                return argv, reasoning_effort
            index = argv.index("--model") + 1
            if separator == ":":
                argv[index] = f"{family}:{reasoning_effort}"
                return argv, reasoning_effort
            argv[index] = family
        return [*argv, "--effort", reasoning_effort], reasoning_effort

    def build_acp_command(
        self,
        workdir: Path,
        *,
        permission_mode: PermissionMode = "ask",
        allow_dangerous_auto: bool = False,
        model: str | None = None,
    ) -> list[str]:
        self.validate_options("acp", permission_mode, model)
        executable = self.executable()
        if not executable:
            raise InvalidReferenceError(f"{self.name} CLI is unavailable.")
        argv = [*executable, "acp", "--stdio", *self.profile_args]
        if permission_mode == "read-only":
            argv.append("--sandbox")
        elif permission_mode == "auto" and allow_dangerous_auto:
            argv.append("--dangerously-skip-permissions")
        return argv

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        # Text print mode takes its prompt on argv. JSON input supports long packets over stdin.
        permission = {"read-only": "plan", "ask": "accept-edits", "auto": "auto"}[mode]
        argv = [
            *base,
            "--print=",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--mode",
            permission,
        ]
        if mode != "auto":
            argv.append("--sandbox")
        if dangerous:
            argv.append("--dangerously-skip-permissions")
        if model:
            argv.extend(["--model", model])
        if resume:
            argv.extend(["--conversation", resume])
        payload = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False)
        return argv, payload + "\n"

    def _parse_frame(self, frame: dict[str, Any]) -> list[NormalizedStreamEvent]:
        if frame.get("event") != "step_update":
            return super()._parse_frame(frame)
        step = _object(frame.get("step_update"))
        events = _session(step.get("conversation_id"))
        if step.get("text_delta") and step.get("step_type") != "user_input":
            kind = "reasoning" if step.get("step_type") in {"thought", "reasoning"} else "delta"
            events.append(NormalizedStreamEvent(kind=kind, text=_text(step["text_delta"])))
        if step.get("step_type") == "tool":
            info = _object(step.get("tool_info"))
            events.append(
                NormalizedStreamEvent(
                    kind="tool_completed" if step.get("state") == "DONE" else "tool_called",
                    tool_name=_text(step.get("tool_name") or info.get("name")),
                    call_id=str(step.get("step_index", "")),
                    args=_object(info.get("parameters")),
                    output=_text(info.get("error") or info.get("output")),
                    ok=not info.get("error"),
                )
            )
        return events
