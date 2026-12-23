from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
)
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import (
    check_code_ref_drift,
    load_workspace_repo_root,
    resolve_code_ref_path,
)
from memcanvas.engine.project_files import root_gitignore

from .repo_binding import read_workspace_meta
from .repo_git import _git, _is_git_repo
from .repo_scan import _IGNORED_DIRS, _is_ignored

if TYPE_CHECKING:
    from memcanvas.workspace import MemCanvasWorkspace


def checkout_reference(ref: Attachment, bound: Path, workdir: Path) -> Attachment:
    """Map relative and absolute repository references into a candidate tree, in memory."""
    raw = Path(ref.uri.strip().removeprefix("file://").split("#", 1)[0])
    relative = raw.relative_to(bound) if raw.is_absolute() else raw
    path = _inspection_path(workdir, relative.as_posix())
    return ref.model_copy(update={"uri": str(path)})


_PREVIEW_BYTES = 1024 * 1024
_DIFF_LIMIT = 256 * 1024


def _inspection_path(root: Path, path: str) -> Path:
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or "\0" in path
        or ":" in path
        or any(p.casefold() in {"", ".", "..", ".git", ".memcanvas"} for p in parts)
    ):
        raise PermissionDeniedError(message="Expected a repository-relative file path.")
    target = root.joinpath(*parts)
    try:
        target = target.resolve()
        if not target.is_relative_to(root) or any(
            part.casefold() in {".git", ".memcanvas"} for part in target.relative_to(root).parts
        ):
            raise PermissionDeniedError(message="Path escapes the repository.")
    except (OSError, RuntimeError) as exc:
        raise PermissionDeniedError(message="Cannot resolve repository path.") from exc
    return target


def _preview(root: Path, path: str) -> str:
    target = _inspection_path(root, path)
    try:
        if not target.is_file():
            raise NotFoundError("Repository file not found.")
        with target.open("rb") as stream:
            data = stream.read(_PREVIEW_BYTES + 1)
        if len(data) > _PREVIEW_BYTES:
            raise InvalidReferenceError("File exceeds the 1 MiB preview limit.")
        if b"\0" in data:
            raise InvalidReferenceError("Binary files cannot be previewed.")
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidReferenceError("Expected a UTF-8 text file.") from exc
    except OSError as exc:
        raise NotFoundError("Cannot read repository file.") from exc


def _visible_files(root: Path, globs: list[str]) -> Iterator[str]:
    ignored = root_gitignore(root)
    if _is_git_repo(root):
        output = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        if output is None:
            raise InvalidReferenceError("Unable to list Git files.")
        candidates = output.split("\0")
    else:
        candidates = []
        for folder, dirs, names in os.walk(root):
            relative = Path(folder).relative_to(root)
            dirs[:] = [
                d
                for d in dirs
                if d not in _IGNORED_DIRS
                and not ignored((relative / d).as_posix(), directory=True)
                and not _is_ignored((relative / d).as_posix(), globs)
            ]
            candidates.extend((relative / name).as_posix() for name in names)
    for path in candidates:
        if not path or ignored(path) or _is_ignored(path, globs):
            continue
        with suppress(PermissionDeniedError, OSError):
            if _inspection_path(root, path).is_file():
                yield path


def inspect_repo_files(
    workspace: MemCanvasWorkspace,
    directory: Path,
    canvas_id: str | None,
    path: str | None = None,
    *,
    folder: str | None = None,
    checkout_root: Path | None = None,
) -> dict[str, Any]:
    bound = load_workspace_repo_root(directory)
    root = checkout_root or bound
    if root is None:
        if path is not None:
            raise NotFoundError("No repository is bound.")
        return {"bound": False, "files": []}
    if folder is not None:
        _inspection_path(root, folder)
    globs = read_workspace_meta(directory)["repo"].get("ignored_globs", [])
    content = _preview(root, path) if path is not None else None
    paths = {path} if path is not None else set(_visible_files(root, globs))
    links: dict[str, list[dict[str, str]]] = {}
    drift: dict[str, str] = {}
    ids = [canvas_id] if canvas_id else workspace.scope.accessible_canvas_ids("human")
    for cid in ids:
        for node in workspace.canvas.list_working_nodes("human", cid):
            if node.status != "active":
                continue
            for ref in node.attachments:
                if ref.type != "code_ref":
                    continue
                try:
                    if checkout_root and bound:
                        ref = checkout_reference(ref, bound, checkout_root)
                    resolved = resolve_code_ref_path(
                        ref.uri, base_dir=directory, allowed_roots=[root]
                    )
                    key = resolved.relative_to(root).as_posix()
                    _inspection_path(root, key)
                except (ValueError, OSError, PermissionDeniedError):
                    continue
                if key not in paths:
                    if path is not None or resolved.exists() or _is_ignored(key, globs):
                        continue
                    paths.add(key)  # Keep deleted bindings discoverable.
                status = check_code_ref_drift(ref, base_dir=directory, allowed_roots=[root])[
                    "status"
                ]
                if status != "ok":
                    drift[key] = "missing" if status == "missing" else "stale"
                link = {"canvas_id": cid, "node_id": node.id, "title": node.title}
                if link not in links.setdefault(key, []):
                    links[key].append(link)

    def entry(key: str) -> dict[str, Any]:
        return {
            "path": key,
            "node_ids": [n["node_id"] for n in links.get(key, [])],
            "nodes": links.get(key, []),
            "drift_status": drift.get(key, "ok"),
        }

    if path is not None:
        return {**entry(path), "content": content, "uri": str(root / path)}
    if folder is not None:
        paths = {key for key in paths if key.startswith(folder + "/")}
    return {"bound": True, "files": [entry(key) for key in sorted(paths)]}
