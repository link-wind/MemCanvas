from __future__ import annotations

import asyncio
import json
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError

from ..account_utils import _PROBE_ERRORS, _label
from ..catalog.identity import classify_codex_account
from ..driver import AgentDriver, DriverCapabilities
from ..events import NormalizedStreamEvent, _conversation_frame, _error, _object, _session, _text


def _codex_frame(frame: dict[str, Any]) -> list[NormalizedStreamEvent]:
    kind = frame.get("type")
    if kind == "thread.started":
        return _session(frame.get("thread_id"))
    if kind not in {"item.started", "item.updated", "item.completed"}:
        return _conversation_frame(frame)

    item = _object(frame.get("item"))
    item_type = item.get("type")
    completed = kind == "item.completed"
    match item_type:
        case "agent_message" | "reasoning" if completed:
            return [
                NormalizedStreamEvent(
                    kind="delta" if item_type == "agent_message" else "reasoning",
                    text=_text(item.get("text")),
                    final=item_type == "agent_message",
                )
            ]
        case "error" if completed:
            return [_error(item.get("message"))]
        case "command_execution" | "file_change" | "mcp_tool_call":
            if kind == "item.updated":
                return []
            name = item_type
            args: dict[str, Any]
            output: Any
            match item_type:
                case "command_execution":
                    args = {"command": item.get("command", "")}
                    output = item.get("aggregated_output")
                case "file_change":
                    args = {"changes": item.get("changes", [])}
                    output = item.get("changes")
                case _:
                    args = _object(item.get("arguments"))
                    output = item.get("result")
                    name = _text(item.get("tool")) or item_type
                    if item.get("server"):
                        name = f"{item['server']}.{name}"
            ok = (
                item.get("status") not in {"failed", "declined", "cancelled"}
                and item.get("exit_code") in {None, 0}
                and not item.get("error")
                and not _object(output).get("is_error")
            )
            return [
                NormalizedStreamEvent(
                    kind="tool_completed" if completed else "tool_called",
                    tool_name=name,
                    call_id=_text(item.get("id")),
                    args=args,
                    output=_text(item.get("error") or output),
                    ok=ok,
                )
            ]
    return []


def _windows(limits: object) -> list[dict[str, int]]:
    windows = []
    if isinstance(limits, dict):
        for name in ("primary", "secondary"):
            window = limits.get(name)
            if not isinstance(window, dict):
                continue
            used = window.get("usedPercent")
            minutes = window.get("windowDurationMins")
            if type(used) is int and 0 <= used <= 100 and type(minutes) is int and minutes > 0:
                windows.append({"minutes": minutes, "used_percent": used})
    return windows


async def _codex(process: asyncio.subprocess.Process) -> dict[str, Any]:
    async def rpc(number: int | None, method: str, params: dict) -> dict:
        frame = {"method": method, "params": params}
        if number is not None:
            frame["id"] = number
        assert process.stdin and process.stdout
        process.stdin.write(json.dumps(frame).encode() + b"\n")
        await process.stdin.drain()
        while number is not None:
            line = await process.stdout.readline()
            if not line:
                raise RuntimeError("App Server disconnected")
            reply = json.loads(line)
            if not isinstance(reply, dict) or "method" in reply or reply.get("id") != number:
                continue
            if "error" in reply or not isinstance(reply.get("result"), dict):
                raise RuntimeError("Account query unavailable")
            return reply["result"]
        return {}

    async with asyncio.timeout(6):
        await rpc(1, "initialize", {"clientInfo": {"name": "memcanvas", "version": "0.3.0"}})
        await rpc(None, "initialized", {})
        reply = await rpc(2, "account/read", {"refreshToken": False})
    kind = classify_codex_account(reply)
    if kind in ("signed_out", "unavailable"):
        return {"status": kind}
    if kind == "custom":
        return {"status": "signed_in", "plan": "Custom Provider"}
    account = reply["account"]
    if kind == "apiKey":
        return {"status": "signed_in", "plan": "API Key"}
    summary: dict[str, Any] = {
        "status": "signed_in",
        "email": _label(account.get("email")),
        "plan": _label(account.get("planType")),
    }
    try:
        async with asyncio.timeout(4):
            limits = await rpc(3, "account/rateLimits/read", {})
            summary["usage"] = _windows(limits.get("rateLimits"))
    except _PROBE_ERRORS:
        pass  # A timeout or unsupported usage RPC does not invalidate the account.
    return summary


class CodexAdapter(AgentDriver):
    capabilities = DriverCapabilities(
        effort_transports=("app-server", "stream-json"),
        native_resume=True,
        account_probe=True,
        folder_read_only=True,
        writable_modes=("ask", "auto"),
        transports=("app-server", "stream-json"),
        steering=True,
        questions=True,
        approvals=True,
        context_usage=True,
    )
    id = "codex"
    name = "Codex CLI"
    description = "Interactive Codex App Server or non-interactive exec with JSONL events."
    supports_model_override = True
    supports_dangerous_auto = True

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        # Sandbox options belong to 'exec', including when 'resume' is its subcommand.
        argv = [
            *base,
            "exec",
            "--json",
            "-C",
            str(workdir),
            "-s",
            "read-only" if mode == "read-only" else "workspace-write",
        ]
        if dangerous:
            argv.append("--approve-for-me")
        if resume:
            argv.extend(["resume", resume])
        if model:
            argv.extend(["-m", model])
        return [*argv, "-"], prompt

    account_args = ("app-server", "--listen", "stdio://")
    account_stdin = True
    probe_account = staticmethod(_codex)

    def start_peer(self, active, emit, *, location, follow_up):
        from ..codex_app_server import CodexAppServer

        executable = self.executable()
        if not executable:
            raise InvalidReferenceError("Codex CLI is unavailable.")
        active.codex = CodexAppServer(
            active,
            emit,
            location=location,
            allow_steer=self.capabilities.steering and not (follow_up or active.coordinated),
            allow_questions=self.capabilities.questions and not follow_up,
        )
        return [*executable, *self.account_args]

    @staticmethod
    def exec_effort(argv, effort):
        if effort not in (
            "none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"
        ):
            return argv, None
        # Keep global exec options before resume, session id and image arguments.
        pos = argv.index("exec") + 1
        return [*argv[:pos], "-c", f"model_reasoning_effort={effort}", *argv[pos:]], effort

    def folder_command(self, argv):
        argv.insert(argv.index("exec") + 1, "--skip-git-repo-check")
        return argv

    def _parse_frame(self, frame):
        return _codex_frame(frame)

    def planner_args(self, model):
        args = [
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--sandbox",
            "read-only",
            "--disable",
            "shell_tool",
            "--disable",
            "apps",
            "--disable",
            "multi_agent",
            "--color",
            "never",
        ]
        if model:
            args.extend(["--model", model])
        return args + ["-"]
