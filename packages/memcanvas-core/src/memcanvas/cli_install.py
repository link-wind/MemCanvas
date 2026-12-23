"""One-command installer wiring MemCanvas MCP, SKILL.md, and hooks into external Coding Agents."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal

TargetName = Literal["claude", "codex", "cursor", "antigravity", "all"]

_SKILL_CONTENT = """---
name: memcanvas-memory
description: Use MemCanvas auditable contractual memory for architecture, caveats, and code drift.
---

# MemCanvas Memory Workflow

1. **Before coding**: call `memcanvas_compile(query="your task")` (omit `canvas_id` to
   auto-route). Respect returned caveats and findings; call `memcanvas_expand` on relevant
   `expansion_hints` before relying on a compressed capsule.
2. **During coding**: record durable decisions, constraints, and module links atomically via
   `memcanvas_mutate` with real `code_ref` paths.
3. **After code changes**: call `memcanvas_sync_drift(action="analyze", canvas_id=...)` to
   detect stale/missing code refs and `memcanvas_trace_impact` for downstream impact.
4. **Milestones**: pack modules into versioned `CapsuleContract` snapshots via `memcanvas_pack`
   so L1/L2 static validation catches version skew, constraint conflicts, and silent omissions.
"""


def _mcp_server_spec(
    profile: Literal["slim", "full"], command: str | None = None
) -> dict[str, Any]:
    args = ["-m", "memcanvas_mcp.cli"] if not command else []
    if profile == "slim":
        args.extend(["--profile", "slim"])
    return {
        "command": command or sys.executable,
        "args": args,
    }


def _merge_json_mcp(path: Path, server_spec: dict[str, Any]) -> Path:
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except ValueError:
            data = {}
    servers = data.setdefault("mcpServers", {})
    if isinstance(servers, dict):
        servers["memcanvas"] = server_spec
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _write_skill(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_SKILL_CONTENT, encoding="utf-8")
    return path


def _install_claude(base: Path, *, scope: str, spec: dict[str, Any]) -> list[str]:
    written: list[str] = []
    mcp_path = (base / ".mcp.json") if scope == "project" else (base / ".claude.json")
    written.append(str(_merge_json_mcp(mcp_path, spec)))
    skill_path = (
        base / ".claude" / "skills" / "memcanvas-memory" / "SKILL.md"
        if scope == "project"
        else base / ".claude" / "skills" / "memcanvas-memory" / "SKILL.md"
    )
    written.append(str(_write_skill(skill_path)))
    return written


def _install_codex(base: Path, *, scope: str, spec: dict[str, Any]) -> list[str]:
    written: list[str] = []
    cfg_path = base / ".codex" / "config.toml"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    existing = cfg_path.read_text(encoding="utf-8") if cfg_path.is_file() else ""
    if "[mcp_servers.memcanvas]" not in existing:
        args_toml = ", ".join(json.dumps(a) for a in spec["args"])
        block = (
            "\n[mcp_servers.memcanvas]\n"
            f"command = {json.dumps(spec['command'])}\n"
            f"args = [{args_toml}]\n"
        )
        cfg_path.write_text(
            existing.rstrip() + "\n" + block if existing.strip() else block.lstrip(),
            encoding="utf-8",
        )
    written.append(str(cfg_path))
    skill_path = base / ".codex" / "skills" / "memcanvas-memory" / "SKILL.md"
    written.append(str(_write_skill(skill_path)))
    return written


def _install_cursor(base: Path, *, scope: str, spec: dict[str, Any]) -> list[str]:
    written: list[str] = []
    mcp_path = base / ".cursor" / "mcp.json"
    written.append(str(_merge_json_mcp(mcp_path, spec)))
    if scope == "project":
        rule_path = base / ".cursor" / "rules" / "memcanvas.mdc"
        rule_path.parent.mkdir(parents=True, exist_ok=True)
        rule_path.write_text(
            "---\ndescription: Use MemCanvas auditable project memory MCP before and after edits.\n"
            "alwaysApply: true\n---\n\n" + _SKILL_CONTENT.split("---\n\n", 1)[-1],
            encoding="utf-8",
        )
        written.append(str(rule_path))
    return written


def _install_antigravity(base: Path, *, scope: str, spec: dict[str, Any]) -> list[str]:
    written: list[str] = []
    mcp_path = (
        base / ".gemini" / "mcp_config.json"
        if scope == "project"
        else base / ".gemini" / "antigravity" / "mcp_config.json"
    )
    written.append(str(_merge_json_mcp(mcp_path, spec)))
    skill_dir = (
        base / ".agents" / "skills" / "memcanvas-memory" / "SKILL.md"
        if scope == "project"
        else base / ".gemini" / "config" / "skills" / "memcanvas-memory" / "SKILL.md"
    )
    written.append(str(_write_skill(skill_dir)))
    return written


def install_integrations(
    target: TargetName,
    *,
    scope: Literal["project", "user"] = "project",
    root: str | Path = ".",
    profile: Literal["slim", "full"] = "slim",
    command: str | None = None,
) -> dict[str, Any]:
    """Install MemCanvas MCP + Skill configuration for one or all supported Coding Agents."""
    base = Path(root).expanduser().resolve() if scope == "project" else Path.home()
    spec = _mcp_server_spec(profile, command=command)
    targets = ("claude", "codex", "cursor", "antigravity") if target == "all" else (target,)
    installers = {
        "claude": _install_claude,
        "codex": _install_codex,
        "cursor": _install_cursor,
        "antigravity": _install_antigravity,
    }
    installed: dict[str, list[str]] = {}
    for name in targets:
        installed[name] = installers[name](base, scope=scope, spec=spec)
    return {
        "target": target,
        "scope": scope,
        "base_dir": str(base),
        "profile": profile,
        "installed": installed,
    }
