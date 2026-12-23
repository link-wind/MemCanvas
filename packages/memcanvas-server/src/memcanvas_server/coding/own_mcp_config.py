"""Read server names only. Never run the CLI, expand credentials or modify its files."""

import json
import os
import tomllib
from pathlib import Path


def _table(value):
    return value if isinstance(value, dict) else {}


def _read(path: Path) -> dict:
    try:
        if path.is_file():
            with path.open("rb") as stream:
                return _table((tomllib if path.suffix == ".toml" else json).load(stream))
    except (OSError, ValueError, RecursionError, OverflowError):
        pass
    return {}


def own_mcp_server_names(agent_id, cwd, *, home=None, env=None) -> set[str]:
    base = Path(home) if home is not None else Path.home()
    env = os.environ if env is None else env
    root = Path(cwd) if cwd is not None else None
    names: set[str] = set()
    if agent_id == "codex":
        config = Path(env.get("CODEX_HOME") or base / ".codex")
        paths = [config / "config.toml"]
        if root:
            paths.append(root / ".codex/config.toml")
        for path in paths:
            names.update(_table(_read(path).get("mcp_servers")))
        return names
    if agent_id == "claude":
        profile = _read(base / ".claude.json")
        names.update(_table(profile.get("mcpServers")))
        paths = [base / ".claude/settings.json"]
        if root:
            projects = _table(profile.get("projects"))
            keys = {str(cwd), str(root)}
            try:
                keys.add(str(root.resolve()))
            except (OSError, RuntimeError, ValueError):
                pass
            for key in keys:
                names.update(_table(_table(projects.get(key)).get("mcpServers")))
            paths.append(root / ".mcp.json")
    elif agent_id in {"gemini", "agy"}:
        folder = base / ".gemini"
        if agent_id == "agy":
            folder /= "antigravity-cli"
        paths = [folder / "settings.json"]
        if root:
            paths.append(root / ".gemini/settings.json")
    else:
        return names
    for path in paths:
        names.update(_table(_read(path).get("mcpServers")))
    return names
