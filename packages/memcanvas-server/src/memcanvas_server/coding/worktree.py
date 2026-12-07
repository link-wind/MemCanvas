"""Prepare coding checkouts and keep a durable registry of managed worktrees."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal

from memcanvas.domain.errors import InvalidReferenceError, NotFoundError, PermissionDeniedError
from pydantic import BaseModel, Field

ExecutionMode = Literal["direct", "worktree"]
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_DIFF_FLAGS = ("--no-ext-diff", "--no-textconv", "--ignore-submodules=all")
_GIT_PORTABLE_ENV = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_PREFIX",
}


class ExecutionEnv(BaseModel):
    run_id: str
    execution_mode: ExecutionMode
    repo_root: Path
    workdir: Path
    branch: str | None = None
    base_ref: str | None = None
    base_head: str | None = None
    before_dirty_paths: list[str] = Field(default_factory=list)
    worktree_path: Path | None = None
    # Direct runs also detect edits to files that were already dirty.
    before_fingerprints: dict[str, str] = Field(default_factory=dict, exclude=True)
    is_git_repo: bool = Field(default=True, exclude=True)


def _git(root: Path, *args: str, required: bool = False, timeout: int = 10) -> str | None:
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            env={
                **{key: value for key, value in os.environ.items() if key not in _GIT_PORTABLE_ENV},
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_NO_LAZY_FETCH": "1",
            },
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        if required:
            raise InvalidReferenceError(f"Git {args[0]} failed: {exc}") from exc
        return None

    if result.returncode == 0:
        return result.stdout
    if required:
        message = (result.stderr.strip() or result.stdout.strip())[-1500:]
        raise InvalidReferenceError(f"Git {args[0]} failed: {message}")
    return None


def _is_git_root(root: Path) -> bool:
    output = _git(root, "rev-parse", "--show-toplevel")
    return output is not None and Path(output.rstrip("\n")).resolve() == root


def _head(root: Path, ref: str = "HEAD") -> str | None:
    return (
        _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}") or ""
    ).strip() or None


def _dirty_paths(root: Path) -> dict[str, str]:
    output = _git(
        root,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--no-renames",
        "--ignore-submodules=all",
        required=True,
    )
    return {entry[3:]: entry[:2] for entry in (output or "").split("\0") if entry}


def _fingerprint(path: Path) -> str:
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return f"symlink:{os.readlink(path)}"
        if stat.S_ISREG(mode):
            with path.open("rb") as stream:
                return f"{mode:o}:{hashlib.file_digest(stream, 'sha256').hexdigest()}"
        return f"mode:{mode:o}"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def _git_fingerprints(root: Path, dirty: dict[str, str]) -> dict[str, str]:
    if not dirty:
        return {}
    index = _git(root, "ls-files", "--stage", "-z", required=True) or ""
    staged: dict[str, list[str]] = {}
    for entry in index.split("\0"):
        state, _, path = entry.partition("\t")
        if path in dirty:
            staged.setdefault(path, []).append(state)
    return {
        path: f"{status}:{staged.get(path)}:{_fingerprint(root / path)}"
        for path, status in dirty.items()
    }


def _plain_fingerprints(root: Path) -> dict[str, str]:
    return {
        (Path(directory) / name).relative_to(root).as_posix(): (
            _fingerprint(Path(directory) / name)
        )
        for directory, dirs, files in os.walk(root, followlinks=False)
        for name in [*files, *(name for name in dirs if (Path(directory) / name).is_symlink())]
    }


def _worktree_root(workspace_dir: Path) -> Path:
    root = workspace_dir.resolve() / "worktrees"
    if root.is_symlink():
        raise PermissionDeniedError(message="Managed worktree root must be a local directory.")
    return root


def _worktree_path(root: Path, run_id: str) -> Path:
    if not _RUN_ID.fullmatch(run_id):
        raise PermissionDeniedError(message="Invalid managed worktree run ID.")
    path = root / run_id
    if path.is_symlink() or path.resolve().parent != root:
        raise PermissionDeniedError(message="Managed worktree path escapes its workspace.")
    return path


@contextmanager
def _registry(root: Path) -> Iterator[dict[str, ExecutionEnv]]:
    # Serialize cross-process read/modify/write transactions around the atomic registry replace.
    root.mkdir(parents=True, exist_ok=True)
    with os.fdopen(
        os.open(root / ".registry.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+"
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / "registry.json"
        if path.is_symlink():
            raise PermissionDeniedError(message="Managed worktree registry must be a local file.")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected an object")
            entries = {key: ExecutionEnv.model_validate(value) for key, value in data.items()}
        except FileNotFoundError:
            entries = {}
        except (OSError, ValueError) as exc:
            raise InvalidReferenceError("Cannot read managed worktree registry.") from exc
        yield entries


def _save_registry(root: Path, entries: dict[str, ExecutionEnv]) -> None:
    data = {key: env.model_dump(mode="json") for key, env in entries.items()}
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, indent=2)
        temporary.replace(root / "registry.json")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def prepare_execution_env(
    workspace_dir: Path,
    repo_root: Path,
    run_id: str,
    *,
    execution_mode: ExecutionMode,
    base_ref: str | None = None,
) -> ExecutionEnv:
    repo_root = repo_root.resolve()
    if not repo_root.is_dir():
        raise InvalidReferenceError("The bound repository directory is unavailable.")
    is_git = _is_git_root(repo_root)
    if execution_mode == "direct":
        dirty = _dirty_paths(repo_root) if is_git else {}
        fingerprints = (
            _git_fingerprints(repo_root, dirty) if is_git else _plain_fingerprints(repo_root)
        )
        branch = _git(repo_root, "symbolic-ref", "--quiet", "--short", "HEAD") if is_git else None
        return ExecutionEnv(
            run_id=run_id,
            execution_mode=execution_mode,
            repo_root=repo_root,
            workdir=repo_root,
            branch=branch.strip() if branch else None,
            base_head=_head(repo_root) if is_git else None,
            before_dirty_paths=sorted(dirty),
            before_fingerprints=fingerprints,
            is_git_repo=is_git,
        )

    base_ref = base_ref or "HEAD"
    base_head = _head(repo_root, base_ref) if is_git else None
    if base_head is None:
        raise InvalidReferenceError(f"Worktree mode requires a Git commit at {base_ref!r}.")

    root = _worktree_root(workspace_dir)
    path = _worktree_path(root, run_id)
    branch = f"memcanvas/{run_id}"
    env = ExecutionEnv(
        run_id=run_id,
        execution_mode=execution_mode,
        repo_root=repo_root,
        workdir=path,
        branch=branch,
        base_ref=base_ref,
        base_head=base_head,
        worktree_path=path,
    )
    with _registry(root) as entries:
        if run_id in entries or path.exists():
            raise InvalidReferenceError(f"Managed worktree '{run_id}' already exists.")
        _git(
            repo_root,
            "worktree",
            "add",
            "-b",
            branch,
            str(path),
            base_head,
            required=True,
            timeout=60,
        )
        entries[run_id] = env
        try:
            _save_registry(root, entries)
        except OSError:
            with suppress(InvalidReferenceError):
                _git(repo_root, "worktree", "remove", "--force", str(path), required=True)
                _git(repo_root, "branch", "-D", "--", branch, required=True)
            raise
    return env


def collect_execution_diff(env: ExecutionEnv) -> dict[str, Any]:
    root = env.workdir
    diff_stat = ""
    if env.is_git_repo:
        dirty = _dirty_paths(root)
        if env.execution_mode == "direct":
            after = _git_fingerprints(root, dirty)
            changed = {path for path in after if env.before_fingerprints.get(path) != after[path]}
            changed.update(env.before_fingerprints.keys() - after.keys())
        else:
            changed = set(dirty)
        head = _head(root)
        flags = (*_DIFF_FLAGS, "--no-renames")
        base = env.base_head or head
        if base and env.execution_mode == "worktree":
            paths = _git(root, "diff", *flags, "--name-only", "-z", base, "--", required=True)
            changed.update(filter(None, (paths or "").split("\0")))
        elif env.base_head and head and head != env.base_head:
            commits = _git(
                root,
                "diff",
                *flags,
                "--name-only",
                "-z",
                env.base_head,
                head,
                "--",
                required=True,
            )
            changed.update(filter(None, (commits or "").split("\0")))
        if changed:
            args = [base] if base else ["--cached"]
            tracked = sorted(path for path in changed if dirty.get(path) != "??")
            diff_stat = (
                (
                    _git(
                        root,
                        "--literal-pathspecs",
                        "diff",
                        *flags,
                        "--stat=80,50,40",
                        *args,
                        "--",
                        *tracked[:200],
                        required=True,
                    )
                    or ""
                ).strip()
                if tracked
                else ""
            )
            notes = []
            if len(tracked) > 200:
                notes.append(f"Showing stats for the first 200 of {len(tracked)} tracked paths.")
            untracked = sorted(path for path in changed if dirty.get(path) == "??")
            if untracked:
                notes.append(f"{len(untracked)} untracked file(s): {', '.join(untracked[:40])}")
            diff_stat = "\n".join(filter(None, [diff_stat, *notes]))
    else:
        after = _plain_fingerprints(root)
        before = env.before_fingerprints
        changed = {
            path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
        }
    return {
        "execution_mode": env.execution_mode,
        "workdir": str(root),
        "branch": env.branch,
        "changed_files": sorted(changed),
        "diff_stat": diff_stat if len(diff_stat) <= 4000 else diff_stat[:3980] + "\n… (truncated)",
    }


def list_managed_worktrees(workspace_dir: Path) -> list[dict[str, Any]]:
    root = _worktree_root(workspace_dir)
    if not root.exists():
        return []
    with _registry(root) as entries:
        result = []
        for run_id, env in sorted(entries.items()):
            path = _worktree_path(root, run_id)
            exists = path.is_dir() and env.worktree_path == path
            dirty_count, ahead_count = 0, 0
            if exists and _is_git_root(path):
                dirty_count = len(_dirty_paths(path))
                if env.base_head:
                    ahead = _git(path, "rev-list", "--count", f"{env.base_head}..HEAD")
                    ahead_count = int(ahead.strip()) if ahead else 0
            result.append(
                {
                    **env.model_dump(mode="json"),
                    "exists": exists,
                    "dirty_count": dirty_count,
                    "ahead_count": ahead_count,
                }
            )
        return result


def cleanup_worktree(
    workspace_dir: Path,
    run_id: str,
    *,
    force: bool = False,
    delete_branch: bool = False,
) -> dict[str, Any]:
    root = _worktree_root(workspace_dir)
    path = _worktree_path(root, run_id)
    if not root.exists():
        raise NotFoundError(f"Managed worktree '{run_id}' not found.")

    with _registry(root) as entries:
        env = entries.get(run_id)
        if env is None:
            raise NotFoundError(f"Managed worktree '{run_id}' not found.")
        if env.worktree_path != path or env.workdir != path:
            raise PermissionDeniedError(message="Managed worktree registry path does not match.")
        if path.exists():
            flags = ("--force",) if force else ()
            _git(env.repo_root, "worktree", "remove", *flags, str(path), required=True)
        else:
            _git(env.repo_root, "worktree", "prune", "--expire", "now", required=True)
        branch_deleted = False
        if (
            delete_branch
            and env.branch == f"memcanvas/{run_id}"
            and _head(env.repo_root, env.branch)
        ):
            _git(env.repo_root, "branch", "-D" if force else "-d", "--", env.branch, required=True)
            branch_deleted = True
        del entries[run_id]
        _save_registry(root, entries)
    return {"run_id": run_id, "removed": True, "branch_deleted": branch_deleted}
