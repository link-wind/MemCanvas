"""Local host registry. Only public_view and opaque session hashes cross the API."""

import hashlib
import json
import os
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from memcanvas_server.contracts.host_mcp import HostMcpCreate, HostMcpPatch

from .own_mcp_config import own_mcp_server_names

DIALECTS = ("codex", "claude", "agy", "gemini")
_HASH_KEY = secrets.token_bytes(32)


class Registry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    builtin_memcanvas_enabled: bool = True
    servers: list[HostMcpCreate] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique(self):
        if len({s.name for s in self.servers}) != len(self.servers):
            raise ValueError("Duplicate server")
        return self

    def public_view(self, cwd):
        names = {"memcanvas", *(server.name for server in self.servers)}
        return dict(
            builtin_memcanvas_enabled=self.builtin_memcanvas_enabled,
            servers=[
                dict(
                    **s.model_dump(exclude={"env", "headers"}),
                    env_keys=sorted(s.env),
                    header_keys=sorted(s.headers),
                )
                for s in self.servers
            ],
            shadowed_by_agent={
                agent: sorted(names & own_mcp_server_names(agent, cwd)) for agent in DIALECTS
            },
        )


def default_path(*, home=None, env=None):
    override = (os.environ if env is None else env).get("MEMCANVAS_MCP_REGISTRY_PATH")
    return Path(override) if override else Path(home or Path.home()) / ".memcanvas/mcp_servers.json"


def read_registry(path):
    try:
        return Registry.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return Registry()


def save_registry(path, registry):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            if os.name == "posix":
                os.fchmod(tmp.fileno(), 0o600)
            tmp.write(registry.model_dump_json(indent=2).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def patched(server: HostMcpCreate, patch: HostMcpPatch):
    data = server.model_dump()
    updates = patch.model_dump(exclude_unset=True)
    for key, remove in (("env", "remove_env_keys"), ("headers", "remove_header_keys")):
        for name in updates.pop(remove, []):
            data[key].pop(name, None)
        data[key].update(updates.pop(key, {}))
    return HostMcpCreate.model_validate({**data, **updates})


@dataclass
class HostMcpResolution:
    deliverable: dict[str, dict[str, Any]] = field(default_factory=dict, repr=False)
    shadowed: list[str] = field(default_factory=list)
    ignored_by_dialect: bool = False
    config_hashes: dict[str, str] = field(default_factory=dict)

    def ignore(self):
        self.ignored_by_dialect = True
        self.deliverable.clear()
        self.config_hashes.clear()


def resolve_session_host_mcp(
    agent_id, ws_dir, cwd, *, registry_path=None, home=None, env=None
) -> HostMcpResolution:
    if agent_id not in DIALECTS:
        return HostMcpResolution(ignored_by_dialect=True)
    path = Path(registry_path) if registry_path else default_path(home=home, env=env)
    try:
        registry = read_registry(path)
    except (ValueError, OSError):
        # Never start arbitrary commands from a partially valid registry.
        return HostMcpResolution(ignored_by_dialect=True)
    own = own_mcp_server_names(agent_id, cwd, home=home, env=env)
    configs = {
        s.name: s.model_dump(exclude={"name", "enabled"}, exclude_none=True)
        for s in registry.servers
        if s.enabled
    }
    if registry.builtin_memcanvas_enabled:
        prefix = ["--mcp"] if getattr(sys, "frozen", False) else ["-m", "memcanvas_mcp.cli"]
        configs["memcanvas"] = dict(
            transport="stdio",
            command=sys.executable,
            env={},
            args=[*prefix, "--workspace-dir", str(ws_dir), "--profile", "slim"],
        )
    result = HostMcpResolution(shadowed=sorted(own.intersection(configs)))
    for name, config in configs.items():
        if name not in own:
            result.deliverable[name] = config
            result.config_hashes[name] = hashlib.blake2s(
                json.dumps(config, sort_keys=True).encode(), key=_HASH_KEY
            ).hexdigest()
    return result
