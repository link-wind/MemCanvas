"""Command and stream adapters for local headless coding CLIs."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any, ClassVar, Literal

from memcanvas.domain.errors import InvalidReferenceError
from pydantic import BaseModel, Field

CodingAgentId = Literal["claude", "codex", "agy", "dsh", "custom"]
PermissionMode = Literal["read-only", "ask", "auto"]
CodingTransport = Literal["auto", "stream-json", "acp"]


class CodingAgentInfo(BaseModel):
    id: CodingAgentId
    name: str
    available: bool
    executable: str | None = None
    version: str | None = None
    supports_stream_json: bool = True
    supports_resume: bool = False
    supports_acp: bool = False
    description: str
    supported_permissions: list[PermissionMode]
    supports_read_only: bool
    supports_model_override: bool
    supports_dangerous_auto: bool
    acp_supported_permissions: list[PermissionMode] = Field(default_factory=list)
    acp_supports_model_override: bool = False
    permission_notes: str | None = None


class NormalizedStreamEvent(BaseModel):
    kind: Literal["delta", "reasoning", "tool_called", "tool_completed", "session", "error"]
    text: str = ""
    tool_name: str = ""
    call_id: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    output: str = ""
    ok: bool = True
    session_id: str | None = None
    final: bool = False


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(
        isinstance(item, dict) and isinstance(item.get("text"), str) for item in value
    ):
        return "\n".join(item["text"] for item in value)
    return json.dumps(value, ensure_ascii=False) if value is not None else ""


def _session(value: Any) -> list[NormalizedStreamEvent]:
    if isinstance(value, str) and value:
        return [NormalizedStreamEvent(kind="session", session_id=value)]
    return []


def _message_blocks(blocks: Any) -> list[NormalizedStreamEvent]:
    if isinstance(blocks, str):
        return [NormalizedStreamEvent(kind="delta", text=blocks)]
    events: list[NormalizedStreamEvent] = []
    for value in blocks if isinstance(blocks, list) else [blocks]:
        block = _object(value)
        match block.get("type") or block.get("kind"):
            case "text" | "text_delta" | "delta":
                events.append(NormalizedStreamEvent(kind="delta", text=_text(block.get("text"))))
            case "thinking" | "thought" | "reasoning" | "thinking_delta":
                events.append(
                    NormalizedStreamEvent(
                        kind="reasoning",
                        text=_text(
                            block.get("thinking") or block.get("thought") or block.get("text")
                        ),
                    )
                )
            case "tool_use" | "tool_called" | "tool_result" | "tool_completed" as kind:
                called = kind in {"tool_use", "tool_called"}
                events.append(
                    NormalizedStreamEvent(
                        kind="tool_called" if called else "tool_completed",
                        call_id=_text(
                            block.get("tool_use_id") or block.get("call_id") or block.get("id")
                        ),
                        tool_name=_text(block.get("name") or block.get("tool_name")),
                        args=_object(block.get("input") or block.get("args")),
                        output=_text(block.get("output", block.get("content"))),
                        ok=not block.get("is_error") and block.get("ok", True) is not False,
                    )
                )
    return events


def _error(value: Any, *, final: bool = False) -> NormalizedStreamEvent:
    message = _object(value).get("message") or value
    return NormalizedStreamEvent(kind="error", ok=False, text=_text(message), final=final)


def _conversation_frame(frame: dict[str, Any]) -> list[NormalizedStreamEvent]:
    kind = frame.get("type") or frame.get("event") or frame.get("kind")
    match kind:
        case "system" | "init" | "session" | "session.started":
            events = _session(frame.get("session_id") or frame.get("conversation_id"))
            if frame.get("subtype") == "api_retry":
                attempt = frame.get("attempt")
                max_retries = frame.get("max_retries")
                status = frame.get("error_status") or frame.get("error") or "retry"
                label = (
                    f"API retry {attempt}/{max_retries}"
                    if attempt is not None and max_retries is not None
                    else "API retry"
                )
                events.append(NormalizedStreamEvent(kind="reasoning", text=f"{label} ({status})\n"))
            return events
        case "assistant" | "user" | "message":
            message = _object(frame.get("message"))
            return _message_blocks(message.get("content", frame.get("content", frame.get("text"))))
        case "stream_event":
            return _message_blocks(_object(frame.get("event")).get("delta"))
        case "result":
            result = _object(frame.get("result"))
            events = _session(result.get("conversation_id") or frame.get("session_id"))
            error = result.get("error") or frame.get("error")
            text = _text(
                result.get("response") if result else frame.get("result", frame.get("text"))
            )
            if result.get("status") == "ERROR" or frame.get("is_error") or error:
                message = error or frame.get("errors") or text or "CLI reported failure."
                events.append(_error(message, final=True))
            elif text:
                events.append(NormalizedStreamEvent(kind="delta", text=text, final=True))
            return events
        case "error" | "turn.failed":
            return [_error(frame.get("error") or frame.get("message"), final=kind == "turn.failed")]
        case _:
            return _message_blocks(frame)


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


class CodingAgentAdapter:
    id: ClassVar[CodingAgentId]
    name: ClassVar[str]
    description: ClassVar[str]
    supports_stream_json = True
    supports_resume = False
    supports_acp = False
    supports_model_override = False
    supports_dangerous_auto = False
    permission_notes: str | None = None
    permissions: tuple[PermissionMode, ...] = ("auto",)
    acp_permissions: tuple[PermissionMode, ...] = ()

    def supported_permissions(self, transport: CodingTransport) -> tuple[PermissionMode, ...]:
        return self.acp_permissions if transport == "acp" else self.permissions

    def validate_options(
        self, transport: CodingTransport, permission_mode: PermissionMode, model: str | None
    ) -> None:
        if permission_mode not in self.supported_permissions(transport):
            raise InvalidReferenceError(
                f"{self.name} does not support {permission_mode} with {transport}."
            )
        if model and (transport == "acp" or not self.supports_model_override):
            raise InvalidReferenceError(
                f"{self.name} does not support a model override with {transport}."
            )

    def __init__(self, cli_override: str | None = None) -> None:
        self.cli_override = cli_override

    def executable(self) -> list[str]:
        if self.cli_override is not None:
            return [validate_cli_override(self.cli_override)]
        binary = os.environ.get(f"MEMCANVAS_{self.id.upper()}_BIN") or self.id
        path = shutil.which(binary)
        return [str(Path(path).absolute())] if path else []

    def _version(self, command: list[str]) -> str | None:
        if len(command) != 1 or self.id == "custom":
            return None
        try:
            result = subprocess.run(
                [command[0], "--version"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = (result.stdout or result.stderr).strip().splitlines()
        return lines[0][:200] if result.returncode == 0 and lines else None

    def info(self) -> CodingAgentInfo:
        try:
            command = self.executable()
        except InvalidReferenceError:
            command = []
        return CodingAgentInfo(
            id=self.id,
            name=self.name,
            available=bool(command),
            executable=command[0] if command else None,
            version=self._version(command) if self.cli_override is None else None,
            supports_stream_json=self.supports_stream_json,
            supports_resume=self.supports_resume,
            supports_acp=self.supports_acp,
            description=self.description,
            supported_permissions=list(self.supported_permissions("stream-json")),
            supports_read_only="read-only" in self.supported_permissions("stream-json"),
            supports_model_override=self.supports_model_override,
            supports_dangerous_auto=self.supports_dangerous_auto,
            acp_supported_permissions=list(self.acp_permissions),
            permission_notes=self.permission_notes,
        )

    def build_command(
        self,
        workdir: Path,
        prompt: str,
        *,
        permission_mode: PermissionMode | None = None,
        allow_dangerous_auto: bool = False,
        model: str | None = None,
        resume_session_id: str | None = None,
    ) -> tuple[list[str], str | None]:
        permissions = self.supported_permissions("stream-json")
        permission_mode = permission_mode or ("ask" if "ask" in permissions else "auto")
        self.validate_options("stream-json", permission_mode, model)
        executable = self.executable()
        if not executable:
            raise InvalidReferenceError(f"{self.name} CLI is unavailable.")
        if resume_session_id and not self.supports_resume:
            raise InvalidReferenceError(f"{self.name} does not support resuming a session.")
        if resume_session_id and resume_session_id.startswith("-"):
            raise InvalidReferenceError("Invalid external session ID.")
        return self._command(
            executable,
            workdir,
            prompt,
            permission_mode,
            permission_mode == "auto" and allow_dangerous_auto,
            model,
            resume_session_id,
        )

    def build_acp_command(
        self,
        workdir: Path,
        *,
        permission_mode: PermissionMode = "ask",
        allow_dangerous_auto: bool = False,
    ) -> list[str]:
        resolve_coding_transport(self, "acp")
        raise NotImplementedError

    def _command(
        self,
        base: list[str],
        workdir: Path,
        prompt: str,
        mode: PermissionMode,
        dangerous: bool,
        model: str | None,
        resume: str | None,
    ) -> tuple[list[str], str | None]:
        raise NotImplementedError

    def parse_line(self, line: str) -> list[NormalizedStreamEvent]:
        try:
            frame = json.loads(line)
        except ValueError:
            frame = None
        if isinstance(frame, dict):
            return self._parse_frame(frame)
        return [NormalizedStreamEvent(kind="delta", text=line)] if line else []

    def _parse_frame(self, frame: dict[str, Any]) -> list[NormalizedStreamEvent]:
        if str(frame.get("type", "")).startswith(("thread.", "item.", "turn.")):
            return _codex_frame(frame)
        return _conversation_frame(frame)


class ClaudeCodeAdapter(CodingAgentAdapter):
    id = "claude"
    name = "Claude Code"
    description = "Claude Code in headless mode."
    supports_resume = True
    supports_model_override = True
    supports_dangerous_auto = True
    permissions = ("read-only", "ask", "auto")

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


class CodexAdapter(CodingAgentAdapter):
    id = "codex"
    name = "Codex CLI"
    description = "Codex exec with JSONL events and workspace sandboxing."
    supports_resume = True
    supports_model_override = True
    supports_dangerous_auto = True
    permissions = ("read-only", "ask", "auto")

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


class AntigravityAdapter(CodingAgentAdapter):
    id = "agy"
    name = "Antigravity CLI"
    description = "Antigravity headless mode with streaming JSON input and output."
    supports_resume = True
    supports_model_override = True
    supports_dangerous_auto = True
    permissions = ("read-only", "ask", "auto")
    supports_acp = True
    acp_permissions = ("ask", "auto")
    permission_notes = "ACP uses the CLI's configured model and sandbox."


    def build_acp_command(
        self,
        workdir: Path,
        *,
        permission_mode: PermissionMode = "ask",
        allow_dangerous_auto: bool = False,
    ) -> list[str]:
        self.validate_options("acp", permission_mode, None)
        executable = self.executable()
        if not executable:
            raise InvalidReferenceError(f"{self.name} CLI is unavailable.")
        argv = [*executable, "acp", "--stdio"]
        if permission_mode != "auto":
            argv.append("--sandbox")
        elif allow_dangerous_auto:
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


class DshAdapter(CodingAgentAdapter):
    id = "dsh"
    name = "DeepSeek Harness"
    description = "Dsh headless profile with JSON or plain-text output."
    permission_notes = "Permissions are set by the Dsh profile."

    def supported_permissions(self, transport: CodingTransport) -> tuple[PermissionMode, ...]:
        if transport != "acp" and os.environ.get("MEMCANVAS_DSH_READONLY_PROFILE", "").strip():
            return ("read-only", "auto")
        return super().supported_permissions(transport)

    def executable(self) -> list[str]:
        command = super().executable()
        if command or os.environ.get("MEMCANVAS_DSH_BIN"):
            return command
        npx = shutil.which("npx") if os.environ.get("MEMCANVAS_DSH_USE_NPX") == "1" else None
        return [str(Path(npx).absolute()), "--yes", "@deepseek-ai/dsh"] if npx else []

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        profile_key = (
            "MEMCANVAS_DSH_READONLY_PROFILE" if mode == "read-only" else ("MEMCANVAS_DSH_PROFILE")
        )
        profile = (os.environ.get(profile_key) or "").strip() or "headless"
        return [*base, "--profile", profile, prompt], None


class CustomAdapter(CodingAgentAdapter):
    id = "custom"
    name = "Custom CLI"
    description = "Locally configured command receiving the task packet on stdin."
    permission_notes = "The configured command controls its own permissions."

    def executable(self) -> list[str]:
        if self.cli_override is not None:
            return super().executable()
        try:
            argv = shlex.split(os.environ.get("MEMCANVAS_CUSTOM_CODING_CMD", ""))
        except ValueError as exc:
            raise InvalidReferenceError("Invalid MEMCANVAS_CUSTOM_CODING_CMD.") from exc
        executable = shutil.which(argv[0]) if argv else None
        return [str(Path(executable).absolute()), *argv[1:]] if executable else []

    def _command(self, base, workdir, prompt, mode, dangerous, model, resume):
        return base, prompt


_ADAPTERS = {
    adapter.id: adapter
    for adapter in (
        ClaudeCodeAdapter(),
        CodexAdapter(),
        AntigravityAdapter(),
        DshAdapter(),
        CustomAdapter(),
    )
}


def validate_cli_override(value: str) -> str:
    """Accept one absolute executable path, including filenames containing spaces."""
    try:
        path = Path(value).expanduser()
    except RuntimeError as exc:
        raise InvalidReferenceError("Cannot expand the CLI override path.") from exc
    if (
        re.search(r"[\x00-\x1f\x7f;&|<>`$]", value)
        or not path.is_absolute()
        or not path.is_file()
        or not os.access(path, os.X_OK)
    ):
        raise InvalidReferenceError("CLI overrides must be absolute paths to executable files.")
    if os.name == "nt" and path.suffix.lower() not in {".exe", ".com"}:
        raise InvalidReferenceError("CLI overrides on Windows must be executable binaries.")
    return str(path)


def list_coding_agents(
    cli_overrides: dict[str, str] | None = None,
) -> list[CodingAgentInfo]:
    return [get_coding_adapter(agent_id, cli_overrides).info() for agent_id in _ADAPTERS]


def get_coding_adapter(
    agent_id: CodingAgentId, cli_overrides: dict[str, str] | None = None
) -> CodingAgentAdapter:
    try:
        adapter = _ADAPTERS[agent_id]
    except KeyError as exc:
        raise InvalidReferenceError(f"Unknown coding agent: {agent_id!r}.") from exc
    override = (cli_overrides or {}).get(agent_id)
    return type(adapter)(override) if override is not None else adapter


def resolve_coding_transport(
    adapter: CodingAgentAdapter, transport: CodingTransport = "auto"
) -> Literal["stream-json", "acp"]:
    if transport in {"auto", "stream-json"}:
        return "stream-json"
    if transport == "acp":
        if not adapter.supports_acp:
            raise InvalidReferenceError(f"{adapter.name} does not support ACP transport.")
        return "acp"
    raise InvalidReferenceError(f"Unknown coding transport: {transport!r}.")
