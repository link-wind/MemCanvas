from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from memcanvas.atomic_files import atomic_write_text
from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
)

from .repo_binding import bind_workspace_repo, read_workspace_meta, write_workspace_meta
from .repo_seed import init_canvas_from_repo

if TYPE_CHECKING:
    pass


PROJECT_WORKSPACE_DIRNAME = ".memcanvas"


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
        if ws.is_dir() and ((ws / "memcanvas.db").is_file() or (ws / "workspace.json").is_file()):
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
