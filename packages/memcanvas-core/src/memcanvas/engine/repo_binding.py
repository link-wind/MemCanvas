from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from memcanvas.atomic_files import atomic_write_text
from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
)

from .repo_git import _git, _is_git_repo
from .repo_scan import _DEFAULT_IGNORED_GLOBS


class RepoBindingConfig(BaseModel):
    root: str
    default_branch: str = ""
    ignored_globs: list[str] = Field(default_factory=lambda: _DEFAULT_IGNORED_GLOBS.copy())
    preferred_coding_agent: str = "codex"
    auto_sync_drift_after_code_run: bool = True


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
