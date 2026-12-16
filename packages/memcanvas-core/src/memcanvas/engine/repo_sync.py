"""Workspace repository binding, deterministic canvas seeding, and code drift sync."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

from memcanvas.atomic_files import atomic_write_text
from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
    RevisionConflictError,
)
from memcanvas.domain.models import Attachment, Edge, Node, NodeRef
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    default_allowed_code_roots,
    hydrate_code_ref_attachment,
    load_workspace_repo_root,
    resolve_code_ref_path,
)
from memcanvas.engine.code_symbols import build_repo_symbol_graph, reverse_import_distances
from memcanvas.engine.compaction import analyze_canvas_compaction
from memcanvas.engine.composition import trace_canvas_node_impact
from memcanvas.engine.memory import memory_file_path
from memcanvas.engine.project_files import root_gitignore

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace

_IGNORED_DIRS = {
    ".cache",
    ".git",
    ".memcanvas",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "target",
    "workspaces",
}
_DEFAULT_IGNORED_GLOBS = [f"{name}/**" for name in sorted(_IGNORED_DIRS - {"workspaces"})]
_MANIFESTS = {"pyproject.toml", "package.json", "Cargo.toml", "go.mod", "README.md"}
_DOCUMENT_SUFFIXES = {".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc"}
_ASSET_SUFFIXES = {
    ".pdf", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif", ".docx", ".xlsx", ".pptx",
    ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv",
}
_PACKAGE_DIRS = {"apps", "crates", "packages", "services"}
_SOURCE_CONTAINERS = {"src", "lib", "app", "internal", "cmd"}
PROJECT_WORKSPACE_DIRNAME = ".memcanvas"
_LANGUAGES = {
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".css": "CSS",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".go": "Go",
    ".html": "HTML",
    ".java": "Java",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".kt": "Kotlin",
    ".lua": "Lua",
    ".php": "PHP",
    ".py": "Python",
    ".rb": "Ruby",
    ".rs": "Rust",
    ".scala": "Scala",
    ".sh": "Shell",
    ".sql": "SQL",
    ".svelte": "Svelte",
    ".swift": "Swift",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".vue": "Vue",
}
_ENTRY_STEMS = {"__init__", "__main__", "app", "cli", "index", "lib", "main", "server"}
_SCAN_SUFFIXES = _LANGUAGES.keys() | _DOCUMENT_SUFFIXES | _ASSET_SUFFIXES
_GUIDE_START = "<!-- memcanvas:start -->"
_GUIDE_END = "<!-- memcanvas:end -->"
_GIT_DIFF_FLAGS = ("--no-ext-diff", "--no-textconv", "--ignore-submodules=all", "-M")


class RepoBindingConfig(BaseModel):
    root: str
    default_branch: str = ""
    ignored_globs: list[str] = Field(default_factory=lambda: _DEFAULT_IGNORED_GLOBS.copy())
    preferred_coding_agent: str = "claude"
    auto_sync_drift_after_code_run: bool = True


class _DirtyFile(TypedDict):
    path: str
    status: str
    previous_path: NotRequired[str]


class _ModuleScan(TypedDict):
    path: str
    entry_files: list[str]


class _RepositoryScan(TypedDict):
    manifests: list[str]
    documents: list[str]
    language_counts: dict[str, int]
    modules: list[_ModuleScan]
    root_entry_files: list[str]
    scanned_file_count: int
    truncated: bool
    is_empty_project: bool


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        decoded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(decoded, dict):
            return decoded
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise InvalidReferenceError(f"Cannot read {path.name} as a JSON object.") from exc
    raise InvalidReferenceError(f"{path.name} must contain a JSON object.")


def read_workspace_meta(workspace_dir: Path) -> dict[str, Any]:
    return _read_json_object(workspace_dir / "workspace.json")


def write_workspace_meta(workspace_dir: Path, meta: dict[str, Any]) -> None:
    atomic_write_text(
        workspace_dir / "workspace.json", json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
    )


def _git(repo_root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), "-c", "core.fsmonitor=false", *args],
            env={
                **os.environ,
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_NO_LAZY_FETCH": "1",
            },
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _is_git_repo(root: Path) -> bool:
    top_level = _git(root, "rev-parse", "--show-toplevel")
    return top_level is not None and Path(top_level.rstrip("\n")).resolve() == root


def _dirty_files(root: Path) -> list[_DirtyFile]:
    # Porcelain -z puts the destination before the source for renames.
    status = (
        _git(
            root,
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--renames",
            "--ignore-submodules=all",
        )
        or ""
    )
    entries = iter(status.rstrip("\0").split("\0"))
    files: list[_DirtyFile] = []
    for entry in entries:
        if not entry:
            continue
        item: _DirtyFile = {"path": entry[3:], "status": entry[:2]}
        if "R" in item["status"] or "C" in item["status"]:
            item["previous_path"] = next(entries)
        files.append(item)
    return files


def _commit_ref(root: Path, ref: str) -> str | None:
    return (
        _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}") or ""
    ).strip() or None


def _committed_changes(
    root: Path, base_ref: str | None, head_ref: str | None
) -> tuple[list[_DirtyFile], str, str | None, str | None]:
    if base_ref is None and head_ref is None:
        return [], "", None, None
    head = _commit_ref(root, head_ref if head_ref is not None else "HEAD")
    base = _commit_ref(root, base_ref if base_ref is not None else f"{head}^1")
    if head is None or (base_ref is not None and base is None):
        raise InvalidReferenceError("Git comparison requires valid commit refs.")
    command = ("diff",) if base else ("diff-tree", "--root", "--no-commit-id", "-r")
    refs = (base, head) if base else (head,)
    output = _git(root, *command, *_GIT_DIFF_FLAGS, "--name-status", "-z", *refs, "--")
    if output is None:
        raise InvalidReferenceError("Cannot read the requested Git comparison.")
    entries = iter(output.rstrip("\0").split("\0"))
    files: list[_DirtyFile] = []
    for status in entries:
        if not status:
            continue
        path = next(entries)
        if status.startswith(("R", "C")):
            files.append({"path": next(entries), "status": status, "previous_path": path})
        else:
            files.append({"path": path, "status": status})
    stat = _git(root, *command, *_GIT_DIFF_FLAGS, "--stat=80,50,40", *refs, "--") or ""
    return files, stat.strip(), base, head


def _change_paths(item: _DirtyFile) -> tuple[str, ...]:
    previous = item.get("previous_path")
    return (previous, item["path"]) if previous else (item["path"],)


def _change_label(item: _DirtyFile) -> str:
    return " -> ".join(_change_paths(item))


def bind_workspace_repo(
    workspace_dir: Path,
    repo_root: str | Path | None,
    *,
    allowed_repo_root: Path | None = None,
    allow_any_repo: bool = True,
    preferred_coding_agent: str | None = None,
    auto_sync_drift_after_code_run: bool | None = None,
    ignored_globs: list[str] | None = None,
) -> dict[str, Any]:
    meta = read_workspace_meta(workspace_dir)
    if repo_root is None or not str(repo_root).strip():
        if "repo" in meta:
            del meta["repo"]
            write_workspace_meta(workspace_dir, meta)
        return {"bound": False, "repo": None, "is_git_repo": False}

    try:
        target = Path(repo_root).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise InvalidReferenceError(f"Invalid repository path: {repo_root}") from exc
    if target == target.parent:
        raise PermissionDeniedError(message="Cannot bind the filesystem root as a repository.")
    if not allow_any_repo and allowed_repo_root is not None:
        allowed_root = allowed_repo_root.resolve()
        if not target.is_relative_to(allowed_root):
            raise PermissionDeniedError(message=f"Repository must be inside {allowed_root}.")
    if not target.is_dir():
        raise NotFoundError(f"Repository directory does not exist: {target}")

    is_git_repo = _is_git_repo(target)
    branch = ""
    if is_git_repo:
        branch = (
            _git(target, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD") or ""
        ).strip().removeprefix("origin/") or (
            _git(target, "symbolic-ref", "--quiet", "--short", "HEAD") or ""
        ).strip()
    previous = meta.get("repo")
    preferences = meta.get("coding_preferences")
    options = dict(preferences) if isinstance(preferences, dict) else {}
    if isinstance(previous, dict):
        options.update(previous)
    options.update(
        {
            key: value
            for key, value in {
                "preferred_coding_agent": preferred_coding_agent,
                "auto_sync_drift_after_code_run": auto_sync_drift_after_code_run,
                "ignored_globs": ignored_globs,
            }.items()
            if value is not None
        }
    )
    options.update(root=str(target), default_branch=branch)
    try:
        config = RepoBindingConfig.model_validate(options)
    except ValidationError as exc:
        raise InvalidReferenceError("Invalid repository binding options.") from exc
    repo = config.model_dump(mode="json")
    if isinstance(preferences, dict):
        for key in ("preferred_coding_agent", "auto_sync_drift_after_code_run"):
            preferences[key] = repo[key]
    meta.update(schema_version=2, repo=repo)
    write_workspace_meta(workspace_dir, meta)
    return {"bound": True, "repo": repo, "repo_root": str(target), "is_git_repo": is_git_repo}


def _is_ignored(path: str, globs: list[str]) -> bool:
    return any(fnmatchcase(path, glob) or path == glob.removesuffix("/**") for glob in globs)


def _entry_files(paths: list[str]) -> list[str]:
    return sorted(
        paths, key=lambda path: (Path(path).stem.lower() not in _ENTRY_STEMS, path.count("/"), path)
    )[:3]


def scan_repository(
    repo_root: Path,
    *,
    max_files: int = 300,
    ignored_globs: list[str] | None = None,
) -> _RepositoryScan:
    """Summarize source, document, and asset paths in a local project."""
    repo_root = repo_root.resolve()
    globs = ignored_globs or []
    git_ignored = root_gitignore(repo_root)
    files: list[str] = []
    truncated = False
    for current, dirs, names in os.walk(repo_root, followlinks=False):
        directory = Path(current)
        dirs[:] = [
            name
            for name in sorted(dirs)
            if name not in _IGNORED_DIRS
            and (directory / name).relative_to(repo_root).as_posix() != "experiments/runs"
            and not _is_ignored((directory / name).relative_to(repo_root).as_posix(), globs)
            and not git_ignored(
                (directory / name).relative_to(repo_root).as_posix(), directory=True
            )
        ]
        for name in sorted(names):
            path = directory / name
            relative = path.relative_to(repo_root).as_posix()
            if relative in {"MEMCANVAS.md", ".mcp.json"}:
                continue
            if path.is_symlink() or _is_ignored(relative, globs) or git_ignored(relative):
                continue
            if name not in _MANIFESTS and path.suffix.lower() not in _SCAN_SUFFIXES:
                continue
            with suppress(OSError, RuntimeError):
                target = path.resolve()
                if target.is_relative_to(repo_root) and target.is_file():
                    if len(files) >= max_files:
                        truncated = True
                        break
                    files.append(relative)
        if truncated:
            break

    manifests: list[str] = []
    documents: list[str] = []
    languages: Counter[str] = Counter()
    groups: dict[str, list[str]] = {}
    root_files: list[str] = []
    # Detect single-package wrappers like `src/my_pkg/api/...` so they expand to sub-modules.
    nested_source_depth: dict[str, int] = {}
    for container in _SOURCE_CONTAINERS:
        second_dirs = {
            path.split("/")[1]
            for path in files
            if path.startswith(f"{container}/") and len(path.split("/")) > 2
            and _LANGUAGES.get(Path(path).suffix.lower()) is not None
        }
        if len(second_dirs) == 1:
            sole = next(iter(second_dirs))
            third_dirs = {
                path.split("/")[2]
                for path in files
                if path.startswith(f"{container}/{sole}/") and len(path.split("/")) > 3
                and _LANGUAGES.get(Path(path).suffix.lower()) is not None
            }
            if len(third_dirs) >= 2:
                nested_source_depth[container] = 3

    for path in files:
        parts = path.split("/")
        language = _LANGUAGES.get(Path(path).suffix.lower())
        if language is None:
            if parts[-1] in _MANIFESTS:
                manifests.append(path)
            else:
                if Path(path).suffix.lower() in _DOCUMENT_SUFFIXES:
                    documents.append(path)
                continue
        else:
            languages[language] += 1
        if len(parts) == 1:
            if language is not None:
                root_files.append(path)
            continue
        if language is None and parts[-1] == "README.md":
            continue
        if parts[0] in _PACKAGE_DIRS and len(parts) > 2:
            depth = 2
        elif parts[0] in nested_source_depth and len(parts) > 3:
            depth = 3
        elif parts[0] in _SOURCE_CONTAINERS and len(parts) > 2:
            depth = 2
        else:
            depth = 1
        entries = groups.setdefault("/".join(parts[:depth]), [])
        if language is not None:
            entries.append(path)

    modules: list[_ModuleScan] = [
        {"path": path, "entry_files": _entry_files(groups[path])}
        for path in sorted(
            groups,
            key=lambda path: (
                not bool(groups[path]),
                path.split("/")[0] not in (_PACKAGE_DIRS | _SOURCE_CONTAINERS),
                path,
            ),
        )[:12]
    ]
    return {
        "manifests": manifests,
        "documents": documents,
        "language_counts": dict(sorted(languages.items())),
        "modules": modules,
        "root_entry_files": _entry_files(root_files),
        "scanned_file_count": len(files),
        "truncated": truncated,
        "is_empty_project": not files and not truncated,
    }


def _code_refs(
    workspace_dir: Path, nodes: list[Node], roots: list[Path] | None,
    *, include_review_data: bool = False,
) -> Iterator[tuple[Node, Attachment, dict[str, Any]]]:
    for node in nodes:
        if node.status != "active":
            continue
        for attachment in node.attachments:
            if attachment.type == "code_ref":
                yield (
                    node,
                    attachment,
                    check_code_ref_drift(
                        attachment, base_dir=workspace_dir, allowed_roots=roots,
                        include_review_data=include_review_data,
                    ),
                )


def get_repo_status(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str = "human",
    *,
    canvas_id: str | None = None,
) -> dict[str, Any]:
    root = load_workspace_repo_root(workspace_dir)
    git_root = root if root is not None and _is_git_repo(root) else None
    canvas_ids = (
        [canvas_id] if canvas_id is not None else workspace.scope.accessible_canvas_ids(actor_id)
    )
    roots = default_allowed_code_roots(workspace_dir)
    counts: Counter[str] = Counter()
    for cid in canvas_ids:
        nodes = workspace.canvas.list_working_nodes(actor_id, cid)
        counts.update(drift["status"] for _, _, drift in _code_refs(workspace_dir, nodes, roots))
    return {
        "bound": root is not None,
        "repo": read_workspace_meta(workspace_dir).get("repo") if root is not None else None,
        "repo_root": str(root) if root is not None else None,
        "is_git_repo": git_root is not None,
        "branch": (_git(git_root, "branch", "--show-current") or "").strip() if git_root else "",
        "head_sha": (_git(git_root, "rev-parse", "--verify", "HEAD") or "").strip()
        if git_root
        else "",
        "dirty_files": _dirty_files(git_root) if git_root else [],
        "stale_code_ref_count": counts["stale"],
        "missing_code_ref_count": counts["missing"],
    }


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


def _creates_cycle(adjacency: dict[str, set[str]], src: str, dst: str) -> bool:
    if src == dst:
        return True
    stack = [dst]
    seen: set[str] = set()
    while stack:
        cur = stack.pop()
        if cur == src:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(adjacency.get(cur, ()))
    return False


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
            "app", "apps", "desktop", "web", "ui", "frontend", "features", "views", "pages",
            "screens", "cli", "cmd", "api", "server", "routes", "handlers", "controllers",
            "gateway", "mcp",
        }:
            return "entry"
        if part in {
            "data", "storage", "db", "database", "protocols", "clients", "adapters", "providers",
            "infra", "integrations", "network", "connectors", "repos", "repositories",
        }:
            return "external"
        if part in {
            "shared", "common", "utils", "util", "lib", "test", "tests", "docs", "scripts",
            "benchmarks", "experiments", "android", "macos", "ios", "linux", "windows", "config",
            "telemetry", "observability",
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
        if surface == "desktop":
            return intro
    else:
        modules_str = ", ".join(m["path"] for m in scan["modules"][:8]) or "root files"
        langs_str = ", ".join(f"{k}({v})" for k, v in scan["language_counts"].items()) or "unknown"
        wip_note = (
            f" There are currently {dirty_count} uncommitted file(s) in git."
            if dirty_count
            else ""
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


def _seed_repo_graph(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    expected_rev: int,
    repo_root: Path,
    scan: _RepositoryScan,
    mode: Literal["new", "existing"],
    *,
    ignored_globs: list[str] | None = None,
) -> tuple[list[str], list[str], int]:
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    dep_adj: dict[str, set[str]] = {}

    def add_node(kind: str, title: str, content: str, **fields: Any) -> str:
        node_id = f"n_{uuid4().hex[:10]}"
        nodes.append(
            {"node_id": node_id, "kind": kind, "title": title, "content": content, **fields}
        )
        return node_id

    def link(src: str, dst: str, relation: str, rationale: str = "") -> None:
        if relation in {"depends_on", "implements", "supersedes"}:
            if _creates_cycle(dep_adj, src, dst):
                return
            dep_adj.setdefault(src, set()).add(dst)
        item: dict[str, Any] = {
            "src_ref": NodeRef(canvas_id=canvas_id, node_id=src).to_uri(),
            "dst_ref": NodeRef(canvas_id=canvas_id, node_id=dst).to_uri(),
            "relation": relation,
        }
        if rationale:
            item["rationale"] = rationale
        links.append(item)

    allowed_roots = default_allowed_code_roots(workspace_dir)

    def mount(paths: list[str]) -> list[Attachment]:
        attachments = []
        for path in paths:
            try:
                target = (repo_root / path).resolve()
                if not target.is_relative_to(repo_root):
                    continue
                if resolve_code_ref_path(path, base_dir=workspace_dir) == target:
                    uri = path
                elif resolve_code_ref_path(str(target)) == target:
                    # Workspace-relative paths take precedence when both copies exist.
                    uri = str(target)
                else:
                    continue
            except (OSError, RuntimeError, ValueError):
                continue
            attachment = hydrate_code_ref_attachment(
                Attachment(type="code_ref", title=Path(path).name, uri=uri),
                base_dir=workspace_dir,
                allowed_roots=allowed_roots,
            )
            if attachment.sha256:
                attachments.append(attachment)
        return attachments

    readme_intro = (
        _readme_excerpt(repo_root)
        if mode == "existing" and "README.md" in scan["manifests"]
        else ""
    )
    root_content = (
        f"{readme_intro}\n\nProject architecture and top-level dependencies."
        if readme_intro
        else "Project architecture and top-level dependencies."
    )
    root_id = add_node(
        "module",
        repo_root.name,
        root_content,
        progress="planned" if mode == "new" else "building",
        attachments=mount(scan["root_entry_files"]) if mode == "existing" else [],
        metadata={
            "repo_init_root": str(repo_root),
            "repo_init_mode": mode,
            "zone": _infer_blueprint_zone(repo_root.name, is_root=True),
        },
    )
    recent_commits: list[str] = []
    dirty_count = 0
    if mode == "new":
        decision_id = add_node(
            "decision",
            "Initial architecture",
            "Start with one project module. Introduce boundaries when distinct responsibilities "
            "and their interfaces become clear.",
        )
        evidence_id = add_node(
            "evidence",
            "Initial quality constraints",
            "Record project constraints before selecting dependencies. Verify the main workflow "
            "before marking the architecture verified.",
            source_ref=repo_root.as_uri(),
        )
        link(decision_id, root_id, "depends_on")
        link(evidence_id, decision_id, "supports")
    else:
        is_git_repo = _is_git_repo(repo_root)
        symbol_graph = build_repo_symbol_graph(
            repo_root, ignored_globs=ignored_globs, max_files=300
        )
        sorted_mod_paths = sorted((m["path"] for m in scan["modules"]), key=len, reverse=True)
        symbols_by_mod: dict[str, list[str]] = {m["path"]: [] for m in scan["modules"]}
        file_count_by_mod: Counter[str] = Counter()
        mod_dep_counts: Counter[tuple[str, str]] = Counter()
        for fpath, summary in symbol_graph["files"].items():
            owner = _module_for_file(fpath, sorted_mod_paths)
            if owner is None:
                continue
            file_count_by_mod[owner] += 1
            for sym in summary.get("symbols", ()):
                if sym.get("parent") is None and sym.get("name"):
                    symbols_by_mod[owner].append(str(sym["name"]))
            for target_file in summary.get("imports", ()):
                target_mod = _module_for_file(target_file, sorted_mod_paths)
                if target_mod is not None and target_mod != owner:
                    mod_dep_counts[(owner, target_mod)] += 1

        module_ids: dict[str, str] = {}
        for module in scan["modules"]:
            mpath = module["path"]
            top_syms = list(dict.fromkeys(symbols_by_mod.get(mpath, [])))[:6]
            fcount = file_count_by_mod.get(mpath, 0)
            parts = [f"Repository module in `{mpath}`."]
            if fcount:
                parts.append(f"Indexed {fcount} source file(s).")
            if top_syms:
                parts.append(f"Key symbols: {', '.join(top_syms)}.")
            module_id = add_node(
                "module",
                mpath,
                " ".join(parts),
                progress="building",
                attachments=mount(module["entry_files"]),
                metadata={"zone": _infer_blueprint_zone(mpath)},
            )
            module_ids[mpath] = module_id
            link(root_id, module_id, "depends_on")

        # Add real cross-module dependency edges detected from static imports (strictly acyclic).
        for (src_mod, dst_mod), weight in sorted(
            mod_dep_counts.items(), key=lambda item: (-item[1], item[0])
        ):
            src_id = module_ids.get(src_mod)
            dst_id = module_ids.get(dst_mod)
            if src_id and dst_id:
                link(
                    src_id,
                    dst_id,
                    "depends_on",
                    rationale=f"Detected {weight} static import(s) from {src_mod} to {dst_mod}",
                )

        if scan["manifests"]:
            ref_id = add_node(
                "reference",
                "Repository manifests and README",
                "Project configuration and documentation detected by the repository scan.",
                attachments=mount(scan["manifests"][:12]),
            )
            link(root_id, ref_id, "references")

        if scan["documents"]:
            docs = scan["documents"][:12]
            doc_id = add_node(
                "reference",
                "Project documents",
                "\n".join(f"- `{path}`" for path in docs),
                attachments=mount(docs) if not is_git_repo else [],
            )
            link(root_id, doc_id, "references")

        if is_git_repo:
            log_out = _git(repo_root, "log", "-n", "5", "--format=%h %s") or ""
            recent_commits = [line.strip() for line in log_out.splitlines() if line.strip()]
            dirty_count = len(_dirty_files(repo_root))

        ev_parts = [
            f"The scan inspected {scan['scanned_file_count']} project paths "
            f"({symbol_graph['total_symbols']} symbols indexed).",
            "Module dependencies reflect static imports and directory layout; "
            "runtime coupling and design intent should be confirmed.",
        ]
        if recent_commits:
            ev_parts.append("Recent commits: " + " | ".join(recent_commits[:3]) + ".")
        if dirty_count:
            ev_parts.append(f"Uncommitted work-in-progress files detected: {dirty_count}.")
        evidence_id = add_node(
            "evidence",
            "Repository scan scope",
            " ".join(ev_parts),
            source_ref=repo_root.as_uri(),
        )
    link(evidence_id, root_id, "qualifies")
    saved, _, _ = workspace.canvas.mutate_graph_batch(
        actor_id, canvas_id, expected_rev=expected_rev, nodes=nodes, links=links
    )
    return [node.id for node in saved], recent_commits, dirty_count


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
            name for name in ("README.md", "CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md")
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
        lines.extend([
            "",
            "## Architecture rules & caveats",
            "- Record durable engineering redlines, invariants, and conventions here.",
            "",
        ])
        content = "\n".join(lines)
    with suppress(FileExistsError):
        with path.open("x", encoding="utf-8") as memory:
            memory.write(content)


def init_canvas_from_repo(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    *,
    canvas_id: str | None = None,
    title: str | None = None,
    mode: Literal["auto", "new", "existing"] = "auto",
    write_agent_guides: bool = False,
    surface: Literal["desktop", "mcp"] = "desktop",
) -> dict[str, Any]:
    from memcanvas.runtime.toolsets import run_epistemic_lint

    repo_root = load_workspace_repo_root(workspace_dir)
    if repo_root is None:
        raise InvalidReferenceError("Bind a repository to this workspace before initializing.")
    if canvas_id is not None:
        workspace.store.get_canvas(canvas_id)
        workspace.scope.require(actor_id, canvas_id, "admin")
    try:
        binding = RepoBindingConfig.model_validate(read_workspace_meta(workspace_dir).get("repo"))
    except ValidationError as exc:
        raise InvalidReferenceError("Invalid repository binding in workspace.json.") from exc
    scan = scan_repository(repo_root, ignored_globs=binding.ignored_globs)
    effective_mode = ("new" if scan["is_empty_project"] else "existing") if mode == "auto" else mode
    guide_updates = _agent_guides(repo_root, workspace_dir.resolve()) if write_agent_guides else {}
    canvas = (
        workspace.canvas.create_canvas(actor_id, title or repo_root.name)
        if canvas_id is None
        else workspace.canvas.get_canvas(actor_id, canvas_id)
    )
    canvas_id = canvas.id
    existing_nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    initialized = any(
        node.status == "active"
        and node.metadata.get("repo_init_root") == str(repo_root)
        and node.metadata.get("repo_init_mode") == effective_mode
        for node in existing_nodes
    )
    recent_commits: list[str] = []
    dirty_count = 0
    if initialized:
        seeded_node_ids: list[str] = []
    else:
        seeded_node_ids, recent_commits, dirty_count = _seed_repo_graph(
            workspace,
            workspace_dir,
            actor_id,
            canvas_id,
            canvas.working_rev,
            repo_root,
            scan,
            effective_mode,
            ignored_globs=binding.ignored_globs,
        )
    _seed_memory_draft(
        workspace_dir,
        repo_root,
        scan,
        effective_mode=effective_mode,
        default_branch=binding.default_branch,
    )
    written_guides = []
    for path, content in guide_updates.items():
        atomic_write_text(path, content)
        written_guides.append(str(path))

    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    edges = workspace.canvas.list_working_edges(actor_id, canvas_id)
    return {
        "canvas_id": canvas_id,
        "canvas": canvas.model_dump(mode="json"),
        "working_rev": canvas.working_rev,
        "effective_mode": effective_mode,
        "repo_root": str(repo_root),
        "scan": scan,
        "seeded_node_ids": seeded_node_ids,
        "lint": run_epistemic_lint(workspace, actor_id, canvas_id, base_dir=workspace_dir),
        "compaction": analyze_canvas_compaction(canvas_id, nodes, edges),
        "written_guides": written_guides,
        "suggested_onboarding_prompt": _build_onboarding_prompt(
            repo_root,
            canvas_id,
            scan,
            effective_mode=effective_mode,
            recent_commits=recent_commits,
            dirty_count=dirty_count,
            surface=surface,
        ),
    }


def ensure_project_workspace_gitignore(workspace_dir: Path, repo_root: Path) -> Path | None:
    """Create `.memcanvas/.gitignore` ignoring runtime files so git status stays clean."""
    ws = workspace_dir.resolve()
    repo = repo_root.resolve()
    if ws != repo / PROJECT_WORKSPACE_DIRNAME:
        return None
    ws.mkdir(parents=True, exist_ok=True)
    gitignore = ws / ".gitignore"
    if gitignore.is_symlink():
        raise InvalidReferenceError(".memcanvas/.gitignore must be a regular file.")
    if not gitignore.exists():
        atomic_write_text(
            gitignore,
            "# Ignore MemCanvas project-local runtime state by default so git status stays clean.\n"
            "# To share MEMORY.md or skills/ in git, replace '*' with selective ignores.\n"
            "*\n",
        )
    return gitignore


def find_project_workspace(start_dir: str | Path) -> Path | None:
    """Walk upward from start_dir to locate a co-located `.memcanvas/` workspace."""
    try:
        current = Path(start_dir).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if current.is_file():
        current = current.parent
    if (current / "memcanvas.db").is_file() or (current / "workspace.json").is_file():
        return current
    for candidate_root in (current, *current.parents):
        ws = candidate_root / PROJECT_WORKSPACE_DIRNAME
        if ws.is_dir() and (
            (ws / "memcanvas.db").is_file() or (ws / "workspace.json").is_file()
        ):
            return ws
    return None


def find_git_repo_root(start_dir: str | Path) -> Path | None:
    """Walk upward from start_dir to find the enclosing Git repository root (excluding $HOME)."""
    try:
        current = Path(start_dir).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if current.is_file():
        current = current.parent
    home = Path.home().resolve()
    for candidate in (current, *current.parents):
        if candidate == candidate.parent or candidate == home:
            break
        if (candidate / ".git").exists():
            return candidate
    return None


def find_bound_workspace(
    start_dir: str | Path,
    *,
    workspaces_root: str | Path | None = None,
) -> Path | None:
    """Find an existing workspace under workspaces_root whose `repo.root` encloses start_dir."""
    try:
        current = Path(start_dir).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if current.is_file():
        current = current.parent

    root_dir = (
        Path(workspaces_root).expanduser().resolve()
        if workspaces_root is not None
        else (Path.home() / PROJECT_WORKSPACE_DIRNAME).resolve()
    )
    if not root_dir.is_dir():
        return None

    best_match: tuple[int, int, Path] | None = None
    for entry in sorted(root_dir.iterdir()):
        if not entry.is_dir() or entry.is_symlink():
            continue
        meta_file = entry / "workspace.json"
        if not meta_file.is_file():
            continue
        try:
            meta = read_workspace_meta(entry)
        except InvalidReferenceError:
            continue
        repo_cfg = meta.get("repo")
        raw_root = repo_cfg.get("root") if isinstance(repo_cfg, dict) else None
        if not isinstance(raw_root, str) or not raw_root.strip():
            continue
        try:
            bound_root = Path(raw_root).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        if current == bound_root or bound_root in current.parents:
            # Prefer deepest matching repo root, and prefer named workspaces over default_workspace.
            is_named = 1 if entry.name != "default_workspace" else 0
            rank = (len(bound_root.parts), is_named)
            if best_match is None or rank > (best_match[0], best_match[1]):
                best_match = (rank[0], rank[1], entry)

    return best_match[2] if best_match is not None else None


def resolve_isolated_repo_workspace(
    repo_root: str | Path,
    *,
    workspaces_root: str | Path | None = None,
) -> Path:
    """Derive a deterministic isolated workspace path under ~/.memcanvas/<repo-slug>."""
    repo = Path(repo_root).expanduser().resolve()
    root_dir = (
        Path(workspaces_root).expanduser().resolve()
        if workspaces_root is not None
        else (Path.home() / PROJECT_WORKSPACE_DIRNAME).resolve()
    )
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", repo.name).strip(".-") or "project"
    if slug == "default_workspace":
        slug = "repo-default_workspace"
    candidate = root_dir / slug
    if candidate.is_dir() and (candidate / "workspace.json").is_file():
        try:
            meta = read_workspace_meta(candidate)
        except InvalidReferenceError:
            meta = {}
        repo_cfg = meta.get("repo")
        bound = repo_cfg.get("root") if isinstance(repo_cfg, dict) else None
        if isinstance(bound, str) and bound.strip():
            try:
                if Path(bound).expanduser().resolve() != repo:
                    short = hashlib.sha256(str(repo).encode("utf-8")).hexdigest()[:6]
                    return root_dir / f"{slug}-{short}"
            except (OSError, RuntimeError, ValueError):
                pass
    return candidate


def init_project_workspace(
    repo_root: str | Path,
    *,
    workspace_dir: str | Path | None = None,
    canvas_id: str | None = None,
    title: str | None = None,
    mode: Literal["auto", "new", "existing"] = "auto",
    write_agent_guides: bool = False,
    write_gitignore: bool = True,
    actor_id: str = "human",
) -> dict[str, Any]:
    """One-step mid-project initialization creating `<repo>/.memcanvas/` and seeding the canvas."""
    from memcanvas.workspace import MemCanvasWorkspace

    try:
        repo = Path(repo_root).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise InvalidReferenceError(f"Invalid repository path: {repo_root}") from exc
    if repo == repo.parent:
        raise PermissionDeniedError(message="Cannot initialize MemCanvas at filesystem root.")
    if not repo.is_dir():
        raise NotFoundError(f"Repository directory does not exist: {repo}")

    ws_dir = (
        Path(workspace_dir).expanduser().resolve()
        if workspace_dir is not None
        else (repo / PROJECT_WORKSPACE_DIRNAME)
    )
    if ws_dir == ws_dir.parent:
        raise PermissionDeniedError(message="Cannot create workspace at filesystem root.")
    ws_dir.mkdir(parents=True, exist_ok=True)
    (ws_dir / "corpus").mkdir(exist_ok=True)
    (ws_dir / "artifacts").mkdir(exist_ok=True)
    (ws_dir / "skills").mkdir(exist_ok=True)

    gitignore = ensure_project_workspace_gitignore(ws_dir, repo) if write_gitignore else None
    meta = read_workspace_meta(ws_dir)
    if not meta:
        write_workspace_meta(
            ws_dir,
            {
                "name": repo.name if ws_dir.name == PROJECT_WORKSPACE_DIRNAME else ws_dir.name,
                "schema_version": 2,
                "default_actor": actor_id,
            },
        )
    binding = bind_workspace_repo(ws_dir, repo, allow_any_repo=True)

    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        target_canvas_id = canvas_id
        if target_canvas_id is None:
            canvases = ws.store.list_canvases()
            # Reuse an existing already-initialized repo canvas for idempotency,
            # or a single empty starter canvas to avoid leaving orphan blank canvases.
            for cvs in canvases:
                nodes = ws.store.list_working_nodes(cvs.id)
                if any(
                    n.status == "active" and n.metadata.get("repo_init_root") == str(repo)
                    for n in nodes
                ):
                    target_canvas_id = cvs.id
                    break
            if target_canvas_id is None and len(canvases) == 1:
                only = canvases[0]
                if not [n for n in ws.store.list_working_nodes(only.id) if n.status != "archived"]:
                    target_canvas_id = only.id
            if target_canvas_id is not None and not ws.scope.has_role(
                actor_id, target_canvas_id, "admin"
            ):
                ws.scope.grant(actor_id, target_canvas_id, "admin")

        init_result = init_canvas_from_repo(
            ws,
            ws_dir,
            actor_id,
            canvas_id=target_canvas_id,
            title=title or repo.name,
            mode=mode,
            write_agent_guides=write_agent_guides,
        )
    return {
        "workspace_dir": str(ws_dir),
        "repo_root": str(repo),
        "is_git_repo": binding["is_git_repo"],
        "gitignore_path": str(gitignore) if gitignore is not None else None,
        **init_result,
    }


def _drift_item(node: Node, attachment: Attachment, drift: dict[str, Any]) -> dict[str, Any]:
    return {
        "node_id": node.id,
        "node_title": node.title,
        "attachment_id": attachment.id,
        "title": attachment.title,
        "uri": attachment.uri,
        "status": drift["status"],
        "expected_sha256": drift["expected_sha256"],
        "current_sha256": drift["current_sha256"],
        "current_file_sha256": drift.get("current_file_sha256"),
        "line_start": attachment.line_start,
        "line_end": attachment.line_end,
    }


def _repo_relative_path(root: Path | None, resolved: Path) -> str | None:
    return resolved.relative_to(root).as_posix() if root and resolved.is_relative_to(root) else None


def _code_impact(
    root: Path,
    workspace_dir: Path,
    mounted: dict[str, set[str]],
    source_paths: set[str],
) -> list[dict[str, Any]]:
    if not source_paths or not mounted:
        return []
    repo = read_workspace_meta(workspace_dir).get("repo") or {}
    graph = build_repo_symbol_graph(root, ignored_globs=repo.get("ignored_globs"))
    impact: list[dict[str, Any]] = []
    for source in sorted(source_paths & graph["importers"].keys()):
        distances = reverse_import_distances(graph["importers"], source)
        for path in sorted(mounted.keys() & distances.keys()):
            depth = distances[path]
            for node_id in sorted(mounted[path] - mounted.get(source, set())):
                impact.append({
                    "node_id": node_id,
                    "source_path": source,
                    "dependent_path": path,
                    "depth": depth,
                    "reason": (
                        f"{path} {'directly' if depth == 1 else 'transitively'} imports {source}"
                    ),
                })
    return impact


def trace_bound_canvas_node_impact(
    workspace_dir: Path | None,
    nodes: list[Node],
    edges: list[Edge],
    canvas_id: str,
    node_id: str | None,
) -> dict[str, Any]:
    """Trace canvas edges and repo-local reverse imports from a mounted source node."""
    affected, traversed, total, dormant_ratio = trace_canvas_node_impact(
        nodes, edges, canvas_id, node_id
    )
    root = load_workspace_repo_root(workspace_dir)
    impact: list[dict[str, Any]] = []
    if workspace_dir is not None and node_id and root is not None and _is_git_repo(root):
        roots = default_allowed_code_roots(workspace_dir)
        mounted: dict[str, set[str]] = {}
        for node in nodes:
            if node.status != "active":
                continue
            for attachment in node.attachments:
                if attachment.type == "code_ref":
                    with suppress(OSError, ValueError):
                        resolved = resolve_code_ref_path(
                            attachment.uri, base_dir=workspace_dir, allowed_roots=roots
                        )
                        if (path := _repo_relative_path(root, resolved)) is not None:
                            mounted.setdefault(path, set()).add(node.id)
        sources = {path for path, ids in mounted.items() if node_id in ids}
        impact = [row for row in _code_impact(root, workspace_dir, mounted, sources)
                  if row["node_id"] != node_id]
        downstream_ids = dict.fromkeys(row["node_id"] for row in impact)
        for dependent_id in downstream_ids:
            downstream, edge_ids, _, _ = trace_canvas_node_impact(
                nodes, edges, canvas_id, dependent_id
            )
            affected = list(dict.fromkeys([*affected, dependent_id, *downstream]))
            traversed = list(dict.fromkeys([*traversed, *edge_ids]))
        if impact:
            affected = [nid for nid in affected if nid != node_id]
            dormant_ratio = round(max(0, total - 1 - len(affected)) / total, 4)
    return {
        "affected_node_ids": affected,
        "affected_edge_ids": traversed,
        "total_nodes": total,
        "dormant_ratio": dormant_ratio,
        "code_impact": impact,
    }


def analyze_canvas_drift(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    *,
    base_ref: str | None = None,
    head_ref: str | None = None,
    changed_files: list[str] | None = None,
) -> dict[str, Any]:
    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    edges = workspace.canvas.list_working_edges(actor_id, canvas_id)
    root = load_workspace_repo_root(workspace_dir)
    roots = default_allowed_code_roots(workspace_dir)
    items: dict[str, list[dict[str, Any]]] = {"stale": [], "missing": [], "untracked": []}
    mounted: dict[str, set[str]] = {}
    changed_paths: set[str] = set()
    missing_by_path: dict[str, list[dict[str, Any]]] = {}
    source_ids: set[str] = set()
    for node, attachment, drift in _code_refs(
        workspace_dir, nodes, roots, include_review_data=True
    ):
        status = drift["status"]
        path = _repo_relative_path(root, Path(drift["resolved_path"]))
        if status in items:
            item = _drift_item(node, attachment, drift)
            items[status].append(item)
            source_ids.add(node.id)
            if path is not None:
                changed_paths.add(path)
                if status == "missing":
                    missing_by_path.setdefault(path, []).append(item)
        if path is not None:
            mounted.setdefault(path, set()).add(node.id)

    tracked: list[_DirtyFile] = []
    untracked: list[_DirtyFile] = []
    diff_stat = ""
    code_impact: list[dict[str, Any]] = []
    renames: list[_DirtyFile] = []
    base_sha = head_sha = None
    if root is not None and _is_git_repo(root):
        committed, committed_stat, base_sha, head_sha = _committed_changes(root, base_ref, head_ref)
        explicit_paths = {path for item in committed for path in _change_paths(item)}
        changes_by_path = {
            _change_paths(item): item for item in [*committed, *_dirty_files(root)]
        }
        reported_paths = {path for paths in changes_by_path for path in paths}
        for raw_path in changed_files or ():
            relative = Path(raw_path)
            if relative.is_absolute() or ".." in relative.parts or not relative.parts:
                raise InvalidReferenceError("Changed files must be repository-relative paths.")
            path = relative.as_posix()
            explicit_paths.add(path)
            if path not in reported_paths:
                changes_by_path[(path,)] = {"path": path, "status": "changed"}
        for paths, item in changes_by_path.items():
            changed_paths.update(paths)
            if item["status"].strip().startswith("R") and "previous_path" in item:
                renames.append(item)
                for missing in missing_by_path.get(item["previous_path"], ()):
                    missing["renamed_to"] = item["path"]
            if any(path in mounted for path in paths):
                tracked.append(item)
            elif any(
                path in explicit_paths or Path(path).suffix.lower() in _LANGUAGES
                or Path(path).name in _MANIFESTS for path in paths
            ):
                untracked.append(item)
        code_impact = _code_impact(root, workspace_dir, mounted, changed_paths)
        diff_sections = [f"Committed\n{committed_stat}"] if committed_stat else []
        for label, flags in (("Unstaged", []), ("Staged", ["--cached"])):
            stat = (
                _git(
                    root,
                    "diff",
                    *flags,
                    "--stat=80,50,40",
                    *_GIT_DIFF_FLAGS,
                )
                or ""
            ).strip()
            if stat:
                diff_sections.append(f"{label}\n{stat}")
        diff_stat = "\n\n".join(diff_sections)
        if len(diff_stat) > 4000:
            diff_stat = diff_stat[:3984].rstrip() + "\n… (truncated)"

    affected_nodes = {row["node_id"] for row in code_impact}
    affected_edges: set[str] = set()
    for node_id in sorted(source_ids | affected_nodes):
        downstream, traversed, _, _ = trace_canvas_node_impact(nodes, edges, canvas_id, node_id)
        affected_nodes.update(downstream)
        affected_edges.update(traversed)

    has_drift = bool(source_ids or untracked or code_impact or renames)
    prompt = ""
    if has_drift:
        changes = [
            *(
                f"{status}: {item['uri']} on {item['node_id']}"
                for status, group in items.items()
                for item in group[:6]
            ),
            *(f"unmounted change: {_change_label(item)}" for item in untracked[:8]),
            *(f"renamed file: {_change_label(item)}" for item in renames if item in tracked),
            *(f"code impact on {row['node_id']}: {row['reason']}" for row in code_impact[:8]),
        ]
        prompt = (
            f"Review source changes on canvas {canvas_id} at revision {canvas.working_rev}. "
            "Propose updates to affected modules, references, and decisions. "
            "Request approval before mutating the graph.\n"
            + "\n".join(f"- {change}" for change in changes)
        )
    return {
        "canvas_id": canvas_id,
        "working_rev": canvas.working_rev,
        "repo_bound": root is not None,
        "base_ref": base_sha,
        "head_ref": head_sha,
        "has_drift": has_drift,
        "stale_items": items["stale"],
        "missing_items": items["missing"],
        "untracked_items": items["untracked"],
        "impact": {
            "source_node_ids": sorted(source_ids),
            "affected_node_ids": sorted(affected_nodes.difference(source_ids)),
            "affected_edge_ids": sorted(affected_edges),
            "affected_canvas_ids": workspace.scope.accessible_canvas_ids(
                actor_id, workspace.composition.trace_impact(canvas_id)
            )
            if source_ids or code_impact
            else [],
            "code_impact": code_impact,
        },
        "tracked_dirty_files": tracked,
        "untracked_repo_changes": untracked,
        "diff_stat": diff_stat,
        "suggested_sync_prompt": prompt,
    }


def refresh_canvas_code_refs(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    *,
    node_ids: list[str] | None = None,
    expected_rev: int | None = None,
    expected_hashes: dict[str, str] | None = None,
    expected_file_hashes: dict[str, str] | None = None,
    mark_verified: bool = False,
) -> dict[str, Any]:
    workspace.scope.require(actor_id, canvas_id, "write")
    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    if expected_rev is not None and expected_rev != canvas.working_rev:
        raise RevisionConflictError(canvas_id, expected_rev, canvas.working_rev)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    if node_ids is not None:
        selected = set(node_ids)
        nodes = [node for node in nodes if node.id in selected]

    roots = default_allowed_code_roots(workspace_dir)
    updates: dict[str, dict[str, Attachment]] = {}
    skipped_missing: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    for node, attachment, drift in _code_refs(
        workspace_dir, nodes, roots, include_review_data=True
    ):
        status = drift["status"]
        key = f"{node.id}:{attachment.id}"
        reviewed = (expected_hashes or {}).get(key, (expected_hashes or {}).get(attachment.id))
        reviewed_file = (expected_file_hashes or {}).get(
            key, (expected_file_hashes or {}).get(attachment.id)
        )
        if status == "missing":
            skipped_missing.append(_drift_item(node, attachment, drift))
        if (
            (reviewed is not None and reviewed != drift["current_sha256"])
            or (reviewed_file is not None and reviewed_file != drift.get("current_file_sha256"))
            or (
                expected_hashes is not None
                and reviewed is None
                and status in {"stale", "untracked"}
            )
        ):
            mismatches.append({
                **_drift_item(node, attachment, drift),
                "reviewed_sha256": reviewed,
                "reviewed_file_sha256": reviewed_file,
            })
            continue
        if status in {"stale", "untracked"}:
            updates.setdefault(node.id, {})[attachment.id] = attachment.model_copy(
                update={
                    "sha256": drift["current_sha256"],
                    "excerpt": drift["excerpt"],
                    "metadata": {**attachment.metadata, "total_lines": drift["total_lines"]},
                }
            )

    incomplete_nodes = {item["node_id"] for item in [*skipped_missing, *mismatches]}
    batch = [
        {
            **node.model_dump(),
            "node_id": node.id,
            "attachments": [updates[node.id].get(att.id, att) for att in node.attachments],
            "progress": "verified"
            if (mark_verified and node.progress == "stale" and node.id not in incomplete_nodes)
            else node.progress,
        }
        for node in nodes
        if node.id in updates
    ]
    saved, _, working_rev = workspace.canvas.mutate_graph_batch(
        actor_id, canvas_id, expected_rev=canvas.working_rev, nodes=batch, links=[]
    )
    return {
        "updated_node_ids": [node.id for node in saved],
        "refreshed_attachment_count": sum(len(attachments) for attachments in updates.values()),
        "skipped_missing": skipped_missing,
        "hash_mismatches": mismatches,
        "working_rev": working_rev,
    }
