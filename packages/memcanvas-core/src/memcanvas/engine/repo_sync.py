"""Workspace repository binding, deterministic canvas seeding, and code drift sync."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from fnmatch import fnmatchcase
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any, Literal, TypedDict
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
    RevisionConflictError,
)
from memcanvas.domain.models import Attachment, Node, NodeRef
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    compute_code_ref_fingerprint,
    default_allowed_code_roots,
    hydrate_code_ref_attachment,
    load_workspace_repo_root,
    resolve_code_ref_path,
)
from memcanvas.engine.compaction import analyze_canvas_compaction
from memcanvas.engine.composition import trace_canvas_node_impact
from memcanvas.engine.memory import memory_file_path
from memcanvas.runtime.toolsets import run_epistemic_lint

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace

_IGNORED_DIRS = {
    ".cache",
    ".git",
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
_PACKAGE_DIRS = {"apps", "crates", "packages", "services"}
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
_GUIDE_START = "<!-- memcanvas:start -->"
_GUIDE_END = "<!-- memcanvas:end -->"


class RepoBindingConfig(BaseModel):
    root: str
    default_branch: str = ""
    ignored_globs: list[str] = Field(default_factory=lambda: _DEFAULT_IGNORED_GLOBS.copy())
    default_execution_mode: Literal["direct", "worktree"] = "direct"
    preferred_coding_agent: str = "claude"
    auto_sync_drift_after_code_run: bool = True


class _DirtyFile(TypedDict):
    path: str
    status: str


class _ModuleScan(TypedDict):
    path: str
    entry_files: list[str]


class _RepositoryScan(TypedDict):
    manifests: list[str]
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


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(content)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def read_workspace_meta(workspace_dir: Path) -> dict[str, Any]:
    return _read_json_object(workspace_dir / "workspace.json")


def write_workspace_meta(workspace_dir: Path, meta: dict[str, Any]) -> None:
    _atomic_write_text(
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
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _is_git_repo(root: Path) -> bool:
    top_level = _git(root, "rev-parse", "--show-toplevel")
    return top_level is not None and Path(top_level.rstrip("\n")).resolve() == root


def _dirty_files(root: Path) -> list[_DirtyFile]:
    # NUL delimiters preserve literal paths. Separate renames into old/new paths for matching.
    status = (
        _git(
            root,
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--no-renames",
            "--ignore-submodules=all",
        )
        or ""
    )
    return [{"path": entry[3:], "status": entry[:2]} for entry in status.split("\0") if entry]


def bind_workspace_repo(
    workspace_dir: Path,
    repo_root: str | Path | None,
    *,
    allowed_repo_root: Path | None = None,
    allow_any_repo: bool = True,
    default_execution_mode: Literal["direct", "worktree"] | None = None,
    preferred_coding_agent: str | None = None,
    auto_sync_drift_after_code_run: bool | None = None,
    ignored_globs: list[str] | None = None,
) -> dict[str, Any]:
    meta = read_workspace_meta(workspace_dir)
    if repo_root is None or not str(repo_root).strip():
        if "repo" in meta:
            del meta["repo"]
            write_workspace_meta(workspace_dir, meta)
        return {"bound": False, "repo": None}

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
    options = dict(previous) if isinstance(previous, dict) else {}
    options.update(
        {
            key: value
            for key, value in {
                "default_execution_mode": default_execution_mode,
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
    """Summarize bounded source and manifest paths without opening repository files."""
    repo_root = repo_root.resolve()
    globs = ignored_globs or []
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
        ]
        for name in sorted(names):
            path = directory / name
            relative = path.relative_to(repo_root).as_posix()
            if _is_ignored(relative, globs):
                continue
            if name not in _MANIFESTS and path.suffix.lower() not in _LANGUAGES:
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
    languages: Counter[str] = Counter()
    groups: dict[str, list[str]] = {}
    root_files: list[str] = []
    for path in files:
        parts = path.split("/")
        language = _LANGUAGES.get(Path(path).suffix.lower())
        if language is None:
            manifests.append(path)
        else:
            languages[language] += 1
        if len(parts) == 1:
            if language is not None:
                root_files.append(path)
            continue
        if language is None and parts[-1] == "README.md":
            continue
        depth = 2 if parts[0] in _PACKAGE_DIRS and len(parts) > 2 else 1
        entries = groups.setdefault("/".join(parts[:depth]), [])
        if language is not None:
            entries.append(path)

    modules: list[_ModuleScan] = [
        {"path": path, "entry_files": _entry_files(groups[path])}
        for path in sorted(
            groups,
            key=lambda path: (
                not bool(groups[path]),
                path.split("/")[0] not in _PACKAGE_DIRS,
                path,
            ),
        )[:8]
    ]
    return {
        "manifests": manifests,
        "language_counts": dict(sorted(languages.items())),
        "modules": modules,
        "root_entry_files": _entry_files(root_files),
        "scanned_file_count": len(files),
        "truncated": truncated,
        "is_empty_project": not files and not truncated,
    }


def _code_refs(
    workspace_dir: Path, nodes: list[Node], roots: list[Path] | None
) -> Iterator[tuple[Node, Attachment, dict[str, Any]]]:
    for node in nodes:
        if node.status != "active":
            continue
        for attachment in node.attachments:
            if attachment.type == "code_ref":
                yield (
                    node,
                    attachment,
                    check_code_ref_drift(attachment, base_dir=workspace_dir, allowed_roots=roots),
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
    sibling = Path(sys.executable).with_name("memcanvas-mcp")
    command = shutil.which("memcanvas-mcp") or (
        str(sibling) if sibling.is_file() else "memcanvas-mcp"
    )
    entry = {**current_entry, "command": command, "args": ["--workspace", str(workspace_dir)]}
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


def _seed_repo_graph(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    expected_rev: int,
    repo_root: Path,
    scan: _RepositoryScan,
    mode: Literal["new", "existing"],
) -> list[str]:
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []

    def add_node(kind: str, title: str, content: str, **fields: Any) -> str:
        node_id = f"n_{uuid4().hex[:10]}"
        nodes.append(
            {"node_id": node_id, "kind": kind, "title": title, "content": content, **fields}
        )
        return node_id

    def link(src: str, dst: str, relation: str) -> None:
        links.append(
            {
                "src_ref": NodeRef(canvas_id=canvas_id, node_id=src).to_uri(),
                "dst_ref": NodeRef(canvas_id=canvas_id, node_id=dst).to_uri(),
                "relation": relation,
            }
        )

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

    root_id = add_node(
        "module",
        repo_root.name,
        "Project architecture and top-level dependencies.",
        progress="planned" if mode == "new" else "building",
        attachments=mount(scan["root_entry_files"]) if mode == "existing" else [],
        metadata={"repo_init_root": str(repo_root), "repo_init_mode": mode},
    )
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
        for module in scan["modules"]:
            module_id = add_node(
                "module",
                module["path"],
                f"Repository module in {module['path']}.",
                progress="building",
                attachments=mount(module["entry_files"]),
            )
            link(root_id, module_id, "depends_on")
        if scan["manifests"]:
            ref_id = add_node(
                "reference",
                "Repository manifests and README",
                "Project configuration and documentation detected by the repository scan.",
                attachments=mount(scan["manifests"][:12]),
            )
            link(root_id, ref_id, "references")
        evidence_id = add_node(
            "evidence",
            "Repository scan scope",
            f"The scan inspected {scan['scanned_file_count']} source and manifest paths. "
            "The resulting graph describes the directory layout. Runtime coupling and design "
            "intent require confirmation.",
            source_ref=repo_root.as_uri(),
        )
    link(evidence_id, root_id, "qualifies")
    saved, _, _ = workspace.canvas.mutate_graph_batch(
        actor_id, canvas_id, expected_rev=expected_rev, nodes=nodes, links=links
    )
    return [node.id for node in saved]


def init_canvas_from_repo(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    *,
    canvas_id: str | None = None,
    title: str | None = None,
    mode: Literal["auto", "new", "existing"] = "auto",
    write_agent_guides: bool = False,
) -> dict[str, Any]:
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
    seeded_node_ids = (
        []
        if initialized
        else _seed_repo_graph(
            workspace,
            workspace_dir,
            actor_id,
            canvas_id,
            canvas.working_rev,
            repo_root,
            scan,
            effective_mode,
        )
    )
    if effective_mode == "new":
        with suppress(FileExistsError):
            with memory_file_path(workspace_dir).open("x", encoding="utf-8") as memory:
                memory.write(
                    "# Workspace Memory\n\n## Project constraints\n\n"
                    "Record architecture decisions, quality criteria, and engineering rules here.\n"
                )
    written_guides = []
    for path, content in guide_updates.items():
        _atomic_write_text(path, content)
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
        "line_start": attachment.line_start,
        "line_end": attachment.line_end,
    }


def analyze_canvas_drift(
    workspace: MemCanvasWorkspace, workspace_dir: Path, actor_id: str, canvas_id: str
) -> dict[str, Any]:
    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    nodes = workspace.canvas.list_working_nodes(actor_id, canvas_id)
    edges = workspace.canvas.list_working_edges(actor_id, canvas_id)
    root = load_workspace_repo_root(workspace_dir)
    roots = default_allowed_code_roots(workspace_dir)
    items: dict[str, list[dict[str, Any]]] = {"stale": [], "missing": [], "untracked": []}
    mounted_paths: set[str] = set()
    for node, attachment, drift in _code_refs(workspace_dir, nodes, roots):
        status = drift["status"]
        if status in items:
            items[status].append(_drift_item(node, attachment, drift))
        path = Path(drift["resolved_path"])
        if root is not None and path.is_relative_to(root):
            mounted_paths.add(path.relative_to(root).as_posix())

    source_ids = sorted({item["node_id"] for group in items.values() for item in group})
    affected_nodes: set[str] = set()
    affected_edges: set[str] = set()
    for node_id in source_ids:
        downstream, traversed, _, _ = trace_canvas_node_impact(nodes, edges, canvas_id, node_id)
        affected_nodes.update(downstream)
        affected_edges.update(traversed)

    tracked: list[_DirtyFile] = []
    untracked: list[_DirtyFile] = []
    diff_stat = ""
    if root is not None and _is_git_repo(root):
        for item in _dirty_files(root):
            path = Path(item["path"])
            if item["path"] in mounted_paths:
                tracked.append(item)
            elif path.suffix.lower() in _LANGUAGES or path.name in _MANIFESTS:
                untracked.append(item)
        diff_sections = []
        for label, flags in (("Unstaged", []), ("Staged", ["--cached"])):
            stat = (
                _git(
                    root,
                    "diff",
                    *flags,
                    "--stat=80,50,40",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--ignore-submodules=all",
                )
                or ""
            ).strip()
            if stat:
                diff_sections.append(f"{label}\n{stat}")
        diff_stat = "\n\n".join(diff_sections)
        if len(diff_stat) > 4000:
            diff_stat = diff_stat[:3984].rstrip() + "\n… (truncated)"

    has_drift = bool(source_ids or untracked)
    prompt = ""
    if has_drift:
        changes = [
            *(
                f"{status}: {item['uri']} on {item['node_id']}"
                for status, group in items.items()
                for item in group[:6]
            ),
            *(f"unmounted change: {item['path']}" for item in untracked[:8]),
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
        "has_drift": has_drift,
        "stale_items": items["stale"],
        "missing_items": items["missing"],
        "untracked_items": items["untracked"],
        "impact": {
            "source_node_ids": source_ids,
            "affected_node_ids": sorted(affected_nodes.difference(source_ids)),
            "affected_edge_ids": sorted(affected_edges),
            "affected_canvas_ids": workspace.scope.accessible_canvas_ids(
                actor_id, workspace.composition.trace_impact(canvas_id)
            )
            if source_ids
            else [],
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
    for node, attachment, drift in _code_refs(workspace_dir, nodes, roots):
        status = drift["status"]
        if status == "ok":
            continue
        if status != "missing":
            try:
                sha, excerpt, total_lines = compute_code_ref_fingerprint(
                    attachment.uri,
                    attachment.line_start,
                    attachment.line_end,
                    base_dir=workspace_dir,
                    allowed_roots=roots,
                )
            except (OSError, ValueError):
                drift = {**drift, "status": "missing", "current_sha256": None}
            else:
                updates.setdefault(node.id, {})[attachment.id] = attachment.model_copy(
                    update={
                        "sha256": sha,
                        "excerpt": excerpt,
                        "metadata": {**attachment.metadata, "total_lines": total_lines},
                    }
                )
                continue
        skipped_missing.append(_drift_item(node, attachment, drift))

    incomplete_nodes = {item["node_id"] for item in skipped_missing}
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
        "working_rev": working_rev,
    }
