"""Lock a Git checkout and measure changes made by a direct coding run."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError
from pydantic import BaseModel, Field

from memcanvas_server.file_lock import lock_exclusive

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
    repo_root: Path
    branch: str | None = None
    base_head: str | None = None
    before_fingerprints: dict[str, str] = Field(default_factory=dict, exclude=True)

    @property
    def workdir(self) -> Path:
        return self.repo_root


def _git_result(root: Path, *args: str, timeout: int = 10) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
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


def _git_error(command: str, result: subprocess.CompletedProcess[str]) -> InvalidReferenceError:
    message = (result.stderr.strip() or result.stdout.strip())[-1500:]
    return InvalidReferenceError(f"Git {command} failed: {message}")


def _git(
    root: Path,
    *args: str,
    required: bool = False,
    timeout: int = 10,
) -> str | None:
    try:
        result = _git_result(root, *args, timeout=timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        if required:
            raise InvalidReferenceError(f"Git {args[0]} failed: {exc}") from exc
        return None

    if result.returncode == 0:
        return result.stdout
    if required:
        raise _git_error(args[0], result)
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


@contextmanager
def lock_repository(repo_root: Path) -> Iterator[None]:
    """Keep a direct run's before/after snapshots exclusive across sidecar processes."""
    root = repo_root.resolve()
    git_dir = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not git_dir or not _is_git_root(root):
        raise InvalidReferenceError("Code Mode requires a bound Git repository.")
    with (Path(git_dir.rstrip("\n")) / "memcanvas-code.lock").open("a+b") as lock:
        try:
            lock_exclusive(lock, blocking=False)
        except BlockingIOError as exc:
            raise InvalidReferenceError(
                "A Code Mode run is already active in this repository."
            ) from exc
        yield


def prepare_execution_env(repo_root: Path, run_id: str) -> ExecutionEnv:
    root = repo_root.resolve()
    dirty = _dirty_paths(root)
    branch = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    return ExecutionEnv(
        run_id=run_id,
        repo_root=root,
        branch=branch.strip() if branch else None,
        base_head=_head(root),
        before_fingerprints=_git_fingerprints(root, dirty),
    )


def collect_execution_diff(env: ExecutionEnv) -> dict[str, Any]:
    root = env.workdir
    diff_stat = ""
    dirty = _dirty_paths(root)
    after = _git_fingerprints(root, dirty)
    changed = {
        path for path in env.before_fingerprints.keys() | after.keys()
        if env.before_fingerprints.get(path) != after.get(path)
    }
    head = _head(root)
    flags = (*_DIFF_FLAGS, "--no-renames")
    base = env.base_head or head
    if head and head != env.base_head:
        if env.base_head:
            commits = _git(
                root, "diff", *flags, "--name-only", "-z", env.base_head, head, "--", required=True
            )
        else:
            commits = _git(root, "ls-tree", "-r", "--name-only", "-z", head, required=True)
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
    return {
        "workdir": str(root),
        "branch": env.branch,
        "head_sha": head,
        "changed_files": sorted(changed),
        "diff_stat": (
            diff_stat if len(diff_stat) <= 4000 else diff_stat[:3980] + "\n… (truncated)"
        ),
    }
