from __future__ import annotations

import json
import re
import shutil
import sys
from contextlib import suppress
from pathlib import Path
from typing import Literal

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.engine.memory import memory_file_path

from .repo_binding import _read_json_object
from .repo_scan import _RepositoryScan

_GUIDE_START = "<!-- memcanvas:start -->"
_GUIDE_END = "<!-- memcanvas:end -->"


def _resolve_mcp_command(workspace_dir: Path) -> tuple[str, list[str]]:
    args = ["--workspace", str(workspace_dir)]
    if getattr(sys, "frozen", False):
        return sys.executable, ["--mcp", *args]
    sibling = Path(sys.executable).with_name("memcanvas-mcp")
    return shutil.which("memcanvas-mcp") or (
        str(sibling) if sibling.is_file() else "memcanvas-mcp"
    ), args


def _agent_guides(repo_root: Path, workspace_dir: Path) -> dict[Path, str]:
    config_path = repo_root / ".mcp.json"
    guide_path = repo_root / "MEMCANVAS.md"
    for path in (config_path, guide_path):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise InvalidReferenceError(f"{path.name} must be a regular file in the repository.")

    config = _read_json_object(config_path)
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise InvalidReferenceError(".mcp.json must contain a JSON object for mcpServers.")
    current_entry = servers.get("memcanvas", {})
    if not isinstance(current_entry, dict):
        raise InvalidReferenceError(
            ".mcp.json must contain a JSON object for mcpServers.memcanvas."
        )
    command, args = _resolve_mcp_command(workspace_dir)
    entry = {**current_entry, "command": command, "args": args}
    updates: dict[Path, str] = {}
    if current_entry != entry:
        servers["memcanvas"] = entry
        updates[config_path] = json.dumps(config, ensure_ascii=False, indent=2) + "\n"

    section = (
        f"{_GUIDE_START}\n# MemCanvas workflow\n\n"
        f"Workspace directory: `{workspace_dir}`\n\n"
        "1. Run `memcanvas_compile` to load the canvas context and constraints.\n"
        "2. Implement and verify the code changes.\n"
        "3. Run `memcanvas_sync_drift` to review changed references and downstream impact.\n"
        "4. Use `memcanvas_mutate` to update affected architecture and decisions.\n"
        f"{_GUIDE_END}"
    )
    if not guide_path.exists():
        updates[guide_path] = section + "\n"
    else:
        try:
            previous = guide_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise InvalidReferenceError("Cannot read MEMCANVAS.md.") from exc
        start = previous.find(_GUIDE_START)
        end = previous.find(_GUIDE_END, start + len(_GUIDE_START))
        if start >= 0 and end >= 0:
            updated = previous[:start] + section + previous[end + len(_GUIDE_END) :]
            if updated != previous:
                updates[guide_path] = updated
    return updates


def _readme_excerpt(repo_root: Path, max_chars: int = 280) -> str:
    readme = repo_root / "README.md"
    if not readme.is_file() or readme.is_symlink():
        return ""
    try:
        lines = [
            line.strip()
            for line in readme.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip() and not line.lstrip().startswith(("#", "![", "[![", "---", "```"))
        ]
    except OSError:
        return ""
    summary = " ".join(lines[:3]).strip()
    return summary[:max_chars] + ("…" if len(summary) > max_chars else "") if summary else ""


def _module_for_file(file_path: str, module_paths: list[str]) -> str | None:
    for mod in module_paths:
        if file_path == mod or file_path.startswith(f"{mod}/"):
            return mod
    return None


def _infer_blueprint_zone(
    module_path: str, *, is_root: bool = False
) -> Literal["entry", "core", "external", "crosscutting"]:
    """Prefer the most specific recognized component, including package suffixes."""
    if is_root:
        return "core"
    for part in reversed(re.split(r"[/\\._-]+", module_path.lower())):
        if part in {
            "app",
            "apps",
            "desktop",
            "web",
            "ui",
            "frontend",
            "features",
            "views",
            "pages",
            "screens",
            "cli",
            "cmd",
            "api",
            "server",
            "routes",
            "handlers",
            "controllers",
            "gateway",
            "mcp",
        }:
            return "entry"
        if part in {
            "data",
            "storage",
            "db",
            "database",
            "protocols",
            "clients",
            "adapters",
            "providers",
            "infra",
            "integrations",
            "network",
            "connectors",
            "repos",
            "repositories",
        }:
            return "external"
        if part in {
            "shared",
            "common",
            "utils",
            "util",
            "lib",
            "test",
            "tests",
            "docs",
            "scripts",
            "benchmarks",
            "experiments",
            "android",
            "macos",
            "ios",
            "linux",
            "windows",
            "config",
            "telemetry",
            "observability",
        }:
            return "crosscutting"
        if part in {"core", "engine", "domain", "services", "compiler"}:
            return "core"
    return "core"


def _build_onboarding_prompt(
    repo_root: Path,
    canvas_id: str,
    scan: _RepositoryScan,
    *,
    effective_mode: Literal["new", "existing"],
    recent_commits: list[str],
    dirty_count: int,
    surface: Literal["desktop", "mcp"] = "desktop",
) -> str:
    if effective_mode == "new":
        intro = (
            f"We just initialized MemCanvas on `{repo_root.name}` (canvas `{canvas_id}`). "
            "Help define the initial system boundaries, key architecture decisions, "
            "engineering constraints in MEMORY.md, and first milestone modules."
        )
    else:
        modules_str = ", ".join(m["path"] for m in scan["modules"][:8]) or "root files"
        langs_str = ", ".join(f"{k}({v})" for k, v in scan["language_counts"].items()) or "unknown"
        wip_note = (
            f" There are currently {dirty_count} uncommitted file(s) in git." if dirty_count else ""
        )
        commits_note = (
            f" Recent commits: {'; '.join(recent_commits[:3])}." if recent_commits else ""
        )
        intro = (
            f"Analyze the bound repository `{repo_root.name}` and upgrade the initial static-scan "
            f"skeleton on canvas `{canvas_id}` into an accurate, deep architecture map. "
            f"Static scan detected languages [{langs_str}] and candidate modules [{modules_str}]."
            f"{commits_note}{wip_note}"
        )
    intro += (
        " Keep module dependencies minimal. Omit transitive shortcuts and avoid linking "
        "one hub to every module."
    )
    if surface == "mcp":
        return (
            f"{intro}\n"
            f"1. Call `memcanvas_overview` with canvas_id=`{canvas_id}` for IDs and working_rev. "
            "Check the README, manifests and key entry files with host tools.\n"
            "2. Use `memcanvas_mutate` with expected_rev to refine seeded nodes by node_id, "
            "link dependencies and attach code_ref evidence. Assign each architectural module "
            "and capsule a 4-zone blueprint `zone` (entry/core/external/crosscutting) and an "
            "optional `extension_point`. For imports use import_zone and import_extension_point.\n"
            "3. Stage tentative decisions with `memcanvas_propose` and record durable conventions "
            "with `memcanvas_memory`. Use `memcanvas_pack` for verified subsystems, including "
            "assumptions, constraints and open_questions. Review composition findings on import."
        )
    if effective_mode == "new":
        return intro
    return (
        f"{intro}\n"
        "Workflow:\n"
        "1. Spend at most 3-5 focused steps reading: call `get_canvas_overview` to inspect the "
        "seeded skeleton node IDs, then `list_repo_files` + `read_repo_file` on README.md, key "
        "design docs (PROJECT_GOALS.md, AGENTS.md, CLAUDE.md), manifests, and the 4-6 most "
        "important module entry files (use `search_repo_code` for targeted checks). Do NOT read "
        "every file in the repo before updating the canvas.\n"
        "2. Immediately call `mutate_graph` to refine each seeded module node (reuse existing "
        "node IDs where appropriate) with real responsibilities, interfaces/dataflows, accurate "
        "`progress`, and key `code_ref` attachments; add real architecture `decision` nodes and "
        "`evidence` / tech-debt caveat nodes grounded in the files you read; fix or enrich "
        "dependency edges.\n"
        "3. If the root canvas becomes dense (>= 8-9 modules), fold cohesive subsystems into "
        "sub-canvases via `compact_subcanvas` or `create_canvas` + `pack_canvas`.\n"
        "4. Record durable project conventions, tech-stack choices, and redlines to MEMORY.md "
        "via `remember_preference`, then provide a concise architecture summary."
    )


def _seed_memory_draft(
    workspace_dir: Path,
    repo_root: Path,
    scan: _RepositoryScan,
    *,
    effective_mode: Literal["new", "existing"],
    default_branch: str,
) -> None:
    path = memory_file_path(workspace_dir)
    if path.exists():
        return
    if effective_mode == "new":
        content = (
            "# Workspace Memory\n\n## Project constraints\n\n"
            "Record architecture decisions, quality criteria, and engineering rules here.\n"
        )
    else:
        langs = ", ".join(f"{k} ({v})" for k, v in scan["language_counts"].items()) or "Unknown"
        manifests = ", ".join(scan["manifests"][:8]) or "None detected"
        existing_guides = [
            name
            for name in ("README.md", "CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md")
            if (repo_root / name).is_file()
        ]
        lines = [
            f"# Workspace Memory — {repo_root.name}",
            "",
            "## Repository baseline",
            f"- Repository root: `{repo_root}`",
            f"- Default branch: `{default_branch or 'HEAD'}`",
            f"- Detected languages: {langs}",
            f"- Manifests: {manifests}",
        ]
        if existing_guides:
            lines.append(f"- Existing project guides: {', '.join(existing_guides)}")
        lines.extend(
            [
                "",
                "## Architecture rules & caveats",
                "- Record durable engineering redlines, invariants, and conventions here.",
                "",
            ]
        )
        content = "\n".join(lines)
    with suppress(FileExistsError):
        with path.open("x", encoding="utf-8") as memory:
            memory.write(content)
