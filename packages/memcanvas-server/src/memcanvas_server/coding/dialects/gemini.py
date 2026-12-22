"""Gemini defaults to ACP. Explicit stream-json retains headless plan mode."""

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

from memcanvas.domain.errors import InvalidReferenceError

from ..driver import AgentDriver, DriverCapabilities
from ..events import NormalizedStreamEvent, _error, _object, _text

LOGIN_REQUIRED = "需要登录 Gemini CLI，请先在终端运行 gemini 完成认证。"


def sign_in_line(line: str) -> bool:
    for token in line.split():
        if token.startswith("https://accounts.google.com/o/oauth2/v2/auth?"):
            redirect = parse_qs(urlsplit(token).query).get("redirect_uri")
            if redirect == ["https://codeassist.google.com/authcode"]:
                return True
    return False


class GeminiAdapter(AgentDriver):
    id = "gemini"
    name = "Gemini CLI"
    description = "Gemini CLI over ACP, with interactive permissions."
    supports_model_override = True
    capabilities = DriverCapabilities(
        transports=("acp", "stream-json"),
        effort_transports=("acp",),
        native_resume=True,
        approvals=True,
        account_probe=True,
        writable_modes=("ask", "auto"),
    )
    acp_permissions = ("read-only", "ask", "auto")
    acp_supports_model_override = True
    account_stderr = True

    def login_error(self, line):
        return LOGIN_REQUIRED if sign_in_line(line) else None

    def acp_launch_options(self, model, resume):
        return dict(model=model, resume_session_id=resume)

    # Probe only ACP initialization. Never pass positional text to an unknown
    # Gemini version (which could interpret it as a prompt) or create a session.
    account_args = ("--acp", "--approval-mode", "default")
    account_stdin = True

    def supported_permissions(self, transport):
        return ("read-only",) if transport == "stream-json" else self.acp_permissions

    def process_env(self, env):
        return {**super().process_env(env), "NO_BROWSER": "true"}

    async def probe_account(self, process):
        async with asyncio.timeout(6):
            request = dict(
                jsonrpc="2.0",
                id=1,
                method="initialize",
                params=dict(protocolVersion=1, clientCapabilities={}),
            )
            process.stdin.write(json.dumps(request).encode() + b"\n")
            await process.stdin.drain()
            while line := await process.stdout.readline():
                if sign_in_line(line.decode(errors="replace")):
                    return {"status": "signed_out"}
                try:
                    status = _object(json.loads(line))
                except ValueError:
                    continue
                if status.get("id") != 1:
                    continue
                if _object(status.get("error")).get("code") == -32000:
                    return {"status": "signed_out"}
                status = _object(status.get("result"))
                if isinstance(status.get("loggedIn"), bool):
                    return {"status": "signed_in" if status["loggedIn"] else "signed_out"}
                # A methods list alone is not evidence of authentication.
                break
        return {"status": "unavailable"}

    def build_acp_command(
        self,
        workdir,
        *,
        permission_mode="ask",
        allow_dangerous_auto=False,
        model=None,
        resume_session_id=None,
    ):
        self.validate_options("acp", permission_mode, model)
        base = self.executable()
        if not base:
            raise InvalidReferenceError("Gemini CLI is unavailable.")
        argv = [*base, *self.account_args]
        if model:
            argv.extend(["--model", model])
        if resume_session_id:
            if resume_session_id.startswith("-"):
                raise InvalidReferenceError("Invalid external session ID.")
            argv.extend(["--resume", resume_session_id])
        return argv

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        argv = [*base, "--output-format", "stream-json", "--approval-mode", "plan"]
        if model:
            argv.extend(["--model", model])
        if resume:
            argv.extend(["--resume", resume])
        return argv, prompt

    def _parse_frame(self, frame):
        match frame.get("type"):
            case "message" if frame.get("role") != "assistant":
                return []
            case "tool_use" | "tool_result" as event:
                return [
                    NormalizedStreamEvent(
                        kind="tool_called" if event == "tool_use" else "tool_completed",
                        call_id=_text(frame.get("tool_id")),
                        tool_name=_text(frame.get("tool_name")),
                        args=_object(frame.get("parameters")),
                        output=_text(frame.get("output")),
                        ok=frame.get("status") != "error",
                    )
                ]
            case "result" if frame.get("status") == "error":
                return [_error(frame.get("error") or "Gemini CLI failed", final=True)]
        return super()._parse_frame(frame)
