"""Lock shared Git operations and measure changes in an assigned checkout."""

from __future__ import annotations

import asyncio
import hashlib
import os
import stat
import subprocess
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError
from memcanvas.engine.repo_sync import checkout_environment
from pydantic import BaseModel, Field

from memcanvas_server.file_lock import lock_exclusive

_DIFF_FLAGS = ("--no-ext-diff", "--no-textconv", "--ignore-submodules=all")


class ExecutionEnv(BaseModel):
    folder_only: bool = False
    run_id: str
    repo_root: Path
    checkout_id: str | None = None
    worktree_path: Path | None = None
    branch: str | None = None
    base_head: str | None = None
    before_fingerprints: dict[str, str] = Field(default_factory=dict, exclude=True)
    before_text: dict[str, bytes] = Field(default_factory=dict, exclude=True)

    @property
    def workdir(self) -> Path:
        return self.worktree_path or self.repo_root


def _git_result(
    root: Path, *args: str, timeout: float = 10,
    env_extra: dict[str, str] | None = None, input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "safe.bareRepository=explicit",
            "-c",
            "gc.auto=0",
            "-c",
            "maintenance.auto=false",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        env={
            **checkout_environment(),
            **(env_extra or {}),
            "GIT_CEILING_DIRECTORIES": str(root.parent),
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
        },
        capture_output=True,
        input=input_text,
        encoding="utf-8",
        errors="surrogateescape" if input_text is not None else "replace",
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


def _lock_path(repo_root: Path) -> Path:
    root = repo_root.resolve()
    git_dir = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not git_dir or not _is_git_root(root):
        raise InvalidReferenceError("Code Mode requires a bound Git repository.")
    return Path(git_dir.rstrip("\n")) / "memcanvas-code.lock"


@asynccontextmanager
async def lock_follow_up(repo_root: Path, cancel: asyncio.Event):
    # The preceding answer can be visible before its final Git snapshot releases
    # this same lock. Waiting synchronously here would block that very runner.
    path = await asyncio.to_thread(_lock_path, repo_root)
    with path.open("a+b") as lock:
        deadline = time.monotonic() + 10
        while not cancel.is_set():
            try:
                lock_exclusive(lock, blocking=False)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise InvalidReferenceError(
                        "Repository still busy. Retry the read-only follow-up.",
                        details={"reason": "repository_busy"},
                    ) from exc
                await asyncio.sleep(0.05)
        else:
            raise asyncio.CancelledError
        yield


@contextmanager
def lock_repository(repo_root: Path, *, wait_seconds: float = 0) -> Iterator[None]:
    """Keep a direct run's before/after snapshots exclusive across sidecar processes."""
    with _lock_path(repo_root).open("a+b") as lock:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                lock_exclusive(lock, blocking=False)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise InvalidReferenceError(
                        "A Code Mode run is already active in this repository.",
                        details={"reason": "repository_busy"},
                    ) from exc
                time.sleep(0.05)
        yield


def _dirty_text(root: Path, dirty: dict[str, str]) -> dict[str, bytes]:
    # A direct run can edit the same uncommitted file twice. HEAD is then
    # the wrong baseline. Never put pre-existing user text in run history.
    remaining = 1024 * 1024
    snapshots = {}
    for name in dirty:
        path = root / name
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > remaining:
                continue
            with path.open("rb") as stream:
                data = stream.read(remaining + 1)
            if len(data) <= remaining and b"\0" not in data:
                snapshots[name] = data
                remaining -= len(data) + 1
                if remaining <= 0 or len(snapshots) >= 256:
                    break
        except OSError:
            continue
    return snapshots


def prepare_execution_env(
    repo_root: Path, run_id: str, *, capture_dirty: bool = True
) -> ExecutionEnv:
    root = repo_root.resolve()
    dirty = _dirty_paths(root)
    branch = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    return ExecutionEnv(
        run_id=run_id,
        repo_root=root,
        branch=branch.strip() if branch else None,
        base_head=_head(root),
        before_fingerprints=_git_fingerprints(root, dirty),
        before_text=_dirty_text(root, dirty) if capture_dirty else {},
    )


def collect_execution_diff(env: ExecutionEnv) -> dict[str, Any]:
    root = env.workdir
    diff_stat = ""
    dirty = _dirty_paths(root)
    after = _git_fingerprints(root, dirty)
    changed = {
        path
        for path in env.before_fingerprints.keys() | after.keys()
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
    # A failed preview must not erase changed_files used for scope checks.
    try:
        stats = _file_stats(env, changed, dirty, head)
    except (OSError, ValueError, subprocess.TimeoutExpired, InvalidReferenceError):
        stats = []
    return {
        "workdir": str(root),
        "branch": env.branch,
        "head_sha": head,
        "changed_files": sorted(changed),
        "changed_file_stats": stats,
        "diff_stat": (
            diff_stat if len(diff_stat) <= 4000 else diff_stat[:3980] + "\n… (truncated)"
        ),
    }


def _line_counts(path: Path) -> int:
    if path.is_symlink() or not path.is_file():
        return 0
    with path.open("rb") as stream:
        count = 0
        tail = b""
        for block in iter(lambda: stream.read(65536), b""):
            if b"\0" in block:
                return 0
            count += block.count(b"\n")
            tail = block[-1:]
        return count + int(bool(tail and tail != b"\n"))


def _dirty_counts(root: Path, name: str, before: bytes) -> tuple[int, int]:
    if not (root / name).exists():
        return 0, before.count(b"\n") + int(bool(before and not before.endswith(b"\n")))
    result = _git_result(
        root, "--literal-pathspecs", "diff", *_DIFF_FLAGS, "--no-index", "--numstat",
        "--", "-", name, input_text=before.decode("utf-8", errors="surrogateescape"),
    )
    if result.returncode not in (0, 1):
        raise InvalidReferenceError("Unable to count per-turn changes.")
    if not result.stdout:
        return 0, 0
    added, deleted, _ = result.stdout.split("\t", 2)
    return (int(added), int(deleted)) if added.isdigit() else (0, 0)


def _file_stats(env, changed, dirty, head):
    if not changed:
        return []
    counts = {}
    root = env.workdir
    tracked = sorted(p for p in changed if p not in env.before_text and dirty.get(p) != "??")
    for offset in range(0, len(tracked) if env.base_head else 0, 128):
        data = _git(
            root,
            "--literal-pathspecs",
            "diff",
            *_DIFF_FLAGS,
            "--no-renames",
            "--numstat",
            "-z",
            env.base_head,
            "--",
            *tracked[offset : offset + 128],
            required=True,
        )
        for entry in filter(None, data.split("\0")):
            added, deleted, path = entry.split("\t", 2)
            counts[path] = (int(added), int(deleted)) if added != "-" else (0, 0)
    stats = []
    for path in sorted(changed):
        additions, deletions = counts.get(path, (0, 0))
        before = env.before_text.get(path)
        if before is not None:
            additions, deletions = _dirty_counts(root, path, before)
        elif dirty.get(path) == "??" or not env.base_head:
            additions = _line_counts(root / path)
        stats.append(
            dict(
                path=path,
                additions=additions,
                deletions=deletions,
                checkout_id=env.checkout_id,
                base_sha=env.base_head,
                head_sha=head,
                **({"dirty_baseline": True} if before is not None else {}),
                worktree_fingerprint=_fingerprint(root / path)
                if path in dirty or before is not None or not env.base_head
                else None,
            )
        )
    return stats
