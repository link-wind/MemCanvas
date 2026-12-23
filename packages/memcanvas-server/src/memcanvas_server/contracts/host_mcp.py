"""Host MCP input and deliberately separate credential-free response shapes."""

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class HostMcpToggle(Input):
    enabled: bool


class HostMcpCreate(Input):
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
    transport: Literal["stdio", "http"]
    enabled: bool = True
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    cwd: str | None = None
    url: str | None = None
    env: dict[str, str] = Field(default_factory=dict, repr=False)
    headers: dict[str, str] = Field(default_factory=dict, repr=False)

    @model_validator(mode="after")
    def validate_server(self):
        if self.name == "memcanvas":
            raise ValueError("Reserved server")
        if self.transport == "stdio":
            if not (self.command or "").strip() or self.url is not None or self.headers:
                raise ValueError("Invalid stdio server")
            if any(not k or "=" in k for k in self.env) or any(
                "\0" in s
                for s in [self.command, *self.args, self.cwd or "", *self.env, *self.env.values()]
            ):
                raise ValueError("Invalid stdio parameters")
        else:
            url = self.url or ""
            parts = urlsplit(url)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.username is not None
                or parts.port == 0
                or re.search(r"[\s\x00-\x1f]", url)
                or self.command is not None
                or self.args
                or self.env
                or self.cwd is not None
            ):
                raise ValueError("Invalid HTTP server")
            if any(
                not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k) or re.search(r"[\r\n\0]", v)
                for k, v in self.headers.items()
            ):
                raise ValueError("Invalid HTTP header")
        return self


class HostMcpPatch(Input):
    enabled: bool | None = None
    command: str | None = None
    args: list[str] | None = None
    cwd: str | None = None
    url: str | None = None
    env: dict[str, str] = Field(default_factory=dict, repr=False)
    headers: dict[str, str] = Field(default_factory=dict, repr=False)
    remove_env_keys: list[str] = Field(default_factory=list)
    remove_header_keys: list[str] = Field(default_factory=list)


class HostMcpServerView(BaseModel):
    name: str
    transport: Literal["stdio", "http"]
    enabled: bool
    command: str | None
    args: list[str]
    cwd: str | None
    url: str | None
    env_keys: list[str]
    header_keys: list[str]


class HostMcpRegistryView(BaseModel):
    builtin_memcanvas_enabled: bool
    servers: list[HostMcpServerView]
    shadowed_by_agent: dict[str, list[str]]


class HostMcpMutation(HostMcpRegistryView):
    affected_session_ids: list[str]


class SessionMcpStatus(BaseModel):
    session_id: str
    delivered: dict[str, str]
    shadowed: list[str]
    ignored: bool
    changed_since_launch: dict[str, Literal["changed", "removed"]]
