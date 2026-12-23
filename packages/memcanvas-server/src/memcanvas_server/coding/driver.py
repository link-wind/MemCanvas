"""Command and stream adapters for local headless coding CLIs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal

from memcanvas.domain.errors import InvalidReferenceError
from pydantic import AfterValidator, BaseModel, Field

from .events import NormalizedStreamEvent, _conversation_frame

_registry: dict[str, AgentDriver] = {}


def register_dialect(driver: AgentDriver | type[AgentDriver]) -> AgentDriver:
    """Register once at startup. Never replace a trusted executable implicitly."""
    if isinstance(driver, type):
        driver = driver()
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", driver.id) or not driver.capabilities.transports:
        raise ValueError("Invalid dialect ID or transports")
    if _registry.setdefault(driver.id, driver) is not driver:
        raise ValueError(f"Already registered: {driver.id}")
    return driver


def unregister_dialect(agent_id: str) -> None:
    _registry.pop(agent_id, None)


def list_dialects() -> tuple[str, ...]:
    return tuple(_registry)


def get_dialect(agent_id: str, cli_overrides: dict[str, str] | None = None) -> AgentDriver:
    try:
        driver = _registry[agent_id]
    except KeyError as exc:
        raise InvalidReferenceError(f"Unknown coding agent: {agent_id!r}.") from exc
    override = (cli_overrides or {}).get(agent_id)
    return type(driver)(override) if override is not None else driver


def _registered(value: str) -> str:
    if value not in _registry:
        raise ValueError("Unknown coding agent")
    return value


CodingAgentId = Annotated[
    str,
    AfterValidator(_registered),
    Field(json_schema_extra=lambda schema: schema.update(enum=list_dialects())),
]
PermissionMode = Literal["read-only", "ask", "auto"]
CodingTransport = Literal["auto", "stream-json", "acp", "app-server"]


@dataclass(frozen=True)
class DriverCapabilities:
    streaming: bool = True
    steering: bool = False
    approvals: bool = False
    questions: bool = False
    native_resume: bool = False
    context_usage: bool = False
    account_probe: bool = False
    writable_modes: tuple[PermissionMode, ...] = ()
    transports: tuple[Literal["stream-json", "acp", "app-server"], ...] = ("stream-json",)
    read_only: bool = True
    folder_read_only: bool = False
    effort_transports: tuple[CodingTransport, ...] = ()


def default_permission(permissions: tuple[PermissionMode, ...]) -> PermissionMode:
    if "ask" in permissions:
        return "ask"
    return "auto" if "auto" in permissions else "read-only"


class CodingAgentInfo(BaseModel):
    id: CodingAgentId
    name: str
    available: bool
    executable: str | None = None
    version: str | None = None
    supports_stream_json: bool = True
    supports_resume: bool = False
    supports_acp: bool = False
    supports_app_server: bool = False
    description: str
    supported_permissions: list[PermissionMode]
    supports_read_only: bool
    supports_model_override: bool
    supports_dangerous_auto: bool
    acp_supported_permissions: list[PermissionMode] = Field(default_factory=list)
    acp_supports_model_override: bool = False
    permission_notes: str | None = None


class AgentDriver:
    """Subclass to provide a command, frame decoder and optional interactive transport."""

    id: ClassVar[CodingAgentId]
    name: ClassVar[str]
    description: ClassVar[str]

    capabilities = DriverCapabilities()
    supports_model_override = False
    supports_dangerous_auto = False
    permission_notes: str | None = None
    acp_supports_model_override = False
    acp_permissions: tuple[PermissionMode, ...] = ()
    account_args: tuple[str, ...] = ()
    account_stdin = False
    account_stderr = False
    control_session = None

    profile: Path | None = None
    profile_args: tuple[str, ...] = ()
    instance_id: str | None = None

    @property
    def provider_instance_id(self):
        return self.instance_id or self.id

    @property
    def continuation_key(self):
        return "codex" if self.id == "codex" else self.provider_instance_id

    def login_error(self, line: str) -> str | None:
        return None

    def acp_launch_options(self, model, resume):
        return {}

    @property
    def supports_resume(self) -> bool:
        return self.capabilities.native_resume

    @property
    def supports_acp(self) -> bool:
        return "acp" in self.capabilities.transports

    @property
    def supports_stream_json(self) -> bool:
        return self.capabilities.streaming and "stream-json" in self.capabilities.transports

    def supported_permissions(self, transport: CodingTransport) -> tuple[PermissionMode, ...]:
        if transport == "acp":
            return self.acp_permissions
        caps = self.capabilities
        return (("read-only",) if caps.read_only else ()) + caps.writable_modes

    def planner_args(self, model: str) -> list[str]:
        raise ValueError("Unsupported drafting agent")

    def start_peer(self, active, emit, *, location, follow_up):
        raise InvalidReferenceError(f"{self.name} has no app-server transport.")

    def folder_command(self, argv: list[str]) -> list[str]:
        return argv

    async def probe_account(self, process) -> dict[str, Any]:
        return {"status": "unavailable"}

    def validate_options(
        self, transport: CodingTransport, permission_mode: PermissionMode, model: str | None
    ) -> None:
        if permission_mode not in self.supported_permissions(transport):
            raise InvalidReferenceError(
                f"{self.name} does not support {permission_mode} with {transport}."
            )
        supports_model = (
            self.acp_supports_model_override if transport == "acp" else self.supports_model_override
        )
        if model and not supports_model:
            raise InvalidReferenceError(
                f"{self.name} does not support a model override with {transport}."
            )

    def __init__(self, cli_override: str | None = None) -> None:
        self.cli_override = cli_override

    def executable(self) -> list[str]:
        if self.cli_override is not None:
            return [validate_cli_override(self.cli_override)]
        configured = os.environ.get(f"MEMCANVAS_{self.id.upper()}_BIN")
        binary = configured or self.id
        path = shutil.which(binary)
        if not path and sys.platform == "darwin" and not configured:
            # LaunchServices does not source shell profiles.
            path = shutil.which(
                binary,
                path=os.pathsep.join(
                    (str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin")
                ),
            )
        return [str(Path(path).absolute())] if path else []

    def process_env(self, env: dict[str, str]) -> dict[str, str]:
        from .instances import profile_env

        env = profile_env(self, dict(env))
        if sys.platform != "darwin":
            return env
        paths = (env.get("PATH") or os.defpath).split(os.pathsep)
        for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
            if folder not in paths:
                paths.append(folder)
        return {**env, "PATH": os.pathsep.join(paths)}

    def _version(self, command: list[str]) -> str | None:
        if len(command) != 1:
            return None
        try:
            result = subprocess.run(
                [command[0], "--version"],
                env=self.process_env(dict(os.environ)),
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
            supports_app_server="app-server" in self.capabilities.transports,
            description=self.description,
            supported_permissions=list(self.supported_permissions("stream-json")),
            supports_read_only="read-only" in self.supported_permissions("stream-json"),
            supports_model_override=self.supports_model_override,
            supports_dangerous_auto=self.supports_dangerous_auto,
            acp_supported_permissions=list(self.acp_permissions),
            acp_supports_model_override=self.acp_supports_model_override,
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
        permission_mode = permission_mode or default_permission(permissions)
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
        return _conversation_frame(frame)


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


def resolve_coding_transport(
    adapter: AgentDriver, transport: CodingTransport = "auto"
) -> Literal["stream-json", "acp", "app-server"]:
    supported = adapter.capabilities.transports
    if transport == "auto":
        return supported[0]
    if transport not in supported:
        label = "ACP" if transport == "acp" else transport
        raise InvalidReferenceError(f"{adapter.name} does not support {label} transport.")
    return transport
