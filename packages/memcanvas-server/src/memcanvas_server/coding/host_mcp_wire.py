"""Per-process MCP wire formats. Temporary files live exactly as long as the CLI."""

import json
import os
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4

from .host_mcp import HostMcpResolution


def _stdio(server):
    return {k: server[k] for k in ("command", "args", "env", "cwd") if k in server}


def acp_servers(resolved):
    def pairs(values):
        return [dict(name=k, value=v) for k, v in values.items()]

    return [
        dict(name=name, command=s["command"], args=s["args"], env=pairs(s["env"]))
        if s["transport"] == "stdio"
        else dict(type="http", name=name, url=s["url"], headers=pairs(s["headers"]))
        for name, s in resolved.deliverable.items()
    ]


def codex_servers(resolved):
    return {
        name: _stdio(s)
        if s["transport"] == "stdio"
        else dict(url=s["url"], http_headers=s["headers"])
        for name, s in resolved.deliverable.items()
    }


class CodexRpcError(RuntimeError):
    pass


async def codex_thread(rpc, method, params, resolved):
    if resolved and resolved.deliverable:
        config = {**params["config"], "mcp_servers": codex_servers(resolved)}
        try:
            return await rpc(2, method, {**params, "config": config})
        except CodexRpcError:
            # Only retry a rejected thread handshake, never a turn/start or a timeout.
            resolved.ignore()
            return await rpc(4, method, params)
    return await rpc(2, method, params)


def _toml(value):
    if isinstance(value, dict):
        return "{" + ",".join(f"{_toml(k)}={_toml(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(_toml, value)) + "]"
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _private_file(directory, data):
    with NamedTemporaryFile("w", dir=directory, suffix=".json", delete=False) as stream:
        json.dump(data, stream)
        return stream.name


def exec_stdio(path):
    """Forward only this MCP child's env, including keys shared by different servers."""
    server = json.loads(Path(path).read_bytes())
    os.execvpe(
        server["command"], [server["command"], *server["args"]], {**os.environ, **server["env"]}
    )


def _codex_exec(argv, servers, environment, directory):
    for server in servers.values():
        if env := server.pop("env", {}):
            # Avoid both process-list exposure and overriding the coding CLI's own environment.
            config = _private_file(directory, {**server, "env": env})
            prefix = [] if getattr(sys, "frozen", False) else ["-m", "memcanvas_server.main"]
            server.update(command=sys.executable, args=[*prefix, "--mcp-stdio", config])
        if headers := server.pop("http_headers", {}):
            refs = {}
            for key, value in headers.items():
                ref = "MEMCANVAS_MCP_" + uuid4().hex
                environment[ref] = value
                refs[key] = ref
            server["env_http_headers"] = refs
    # Codex splits dotted override paths even inside quotes. Quote names inside an inline table.
    pos = argv.index("exec") + 1
    while argv[pos:pos + 1] == ["-c"]:
        pos += 2
    return [*argv[:pos], "-c", "mcp_servers=" + _toml(servers), *argv[pos:]]


@contextmanager
def launch_config(agent, transport, argv, resolved: HostMcpResolution):
    extra_env = {}
    with ExitStack() as stack:
        if resolved.deliverable and transport == "stream-json":
            if agent == "claude":
                directory = stack.enter_context(TemporaryDirectory(prefix="memcanvas-claude-"))
                servers = {
                    name: _stdio(s)
                    if s["transport"] == "stdio"
                    else dict(type="http", url=s["url"], headers=s["headers"])
                    for name, s in resolved.deliverable.items()
                }
                argv = [*argv, "--mcp-config", _private_file(directory, {"mcpServers": servers})]
            elif agent == "codex":
                directory = stack.enter_context(TemporaryDirectory(prefix="memcanvas-codex-"))
                argv = _codex_exec(argv, codex_servers(resolved), extra_env, directory)
            else:
                resolved.ignore()
        yield argv, extra_env


def redactor(resolved):
    values = {
        value
        for server in resolved.deliverable.values()
        for key in ("headers", "env")
        for value in server.get(key, {}).values()
        if value
    }

    def redact(value):
        if not values:
            return value
        if isinstance(value, str):
            for secret in values:
                value = value.replace(secret, "[redacted]")
        elif isinstance(value, dict):
            return {k: redact(v) for k, v in value.items()}
        elif isinstance(value, list):
            return [redact(v) for v in value]
        return value

    return redact
