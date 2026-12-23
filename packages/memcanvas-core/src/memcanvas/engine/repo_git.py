from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import NotRequired, TypedDict

from memcanvas.domain.errors import InvalidReferenceError

_GIT_DIFF_FLAGS = ("--no-ext-diff", "--no-textconv", "--ignore-submodules=all", "-M")


class _DirtyFile(TypedDict):
    path: str
    status: str
    previous_path: NotRequired[str]


_GIT_PORTABLE_ENV = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_PREFIX",
}


def checkout_environment() -> dict[str, str]:
    """Prevent an inherited index or worktree from overriding the assigned cwd."""
    return {key: value for key, value in os.environ.items() if key not in _GIT_PORTABLE_ENV}


def _git_env() -> dict[str, str]:
    return {
        **checkout_environment(),
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1",
    }


def _git(repo_root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), "-c", "core.fsmonitor=false", *args],
            env=_git_env(),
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


def _dirty_files(root: Path, *, required: bool = False) -> list[_DirtyFile]:
    # Porcelain -z puts the destination before the source for renames.
    status = _git(
        root,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--renames",
        "--ignore-submodules=all",
    )
    if status is None and required:
        raise InvalidReferenceError("Unable to read Git status.")
    entries = iter((status or "").rstrip("\0").split("\0"))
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


def local_branches(root: Path) -> tuple[list[str], str | None]:
    # short may include a "heads/" prefix on a tag collision. Strip only the
    # exact refs/heads/ prefix for the identity we accept back from clients.
    refs = _git(
        root, "for-each-ref", "--format=%(refname:short)%00%(HEAD)%00%(refname)", "refs/heads"
    )
    if refs is None:
        raise InvalidReferenceError("Unable to list local Git branches.")
    branches = []
    current = None
    for line in refs.split("\n"):
        if line:
            _, marker, ref = line.split("\0")
            branch = ref.removeprefix("refs/heads/")
            branches.append(branch)
            if marker == "*":
                current = branch
    # Unborn branches have no local ref yet.
    if current is None:
        symbolic = _git(root, "symbolic-ref", "-q", "HEAD")
        if symbolic:
            current = symbolic.rstrip("\n").removeprefix("refs/heads/")
    return branches, current


def switch_local_branch(root: Path, branch: str) -> None:
    if (
        not branch
        or branch.startswith("-")
        or ".." in branch
        or re.search(r"[\x00-\x1f\x7f]", branch)
        or re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", branch)
        or branch not in local_branches(root)[0]
    ):
        raise ValueError("Choose an existing local branch.")
    # Do not run repository hooks or guess a tracking branch if the ref vanished.
    if (
        _git(
            root,
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "checkout.guess=false",
            "switch",
            "--",
            branch,
        )
        is None
    ):
        raise InvalidReferenceError(
            "Cannot switch branches. Check for conflicting local changes or another worktree "
            "using this branch."
        )
