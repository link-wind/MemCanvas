from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from threading import Timer
from typing import Any

from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
)
from memcanvas.engine.artifacts import load_workspace_repo_root

from .repo_files import _DIFF_LIMIT, _inspection_path, _preview
from .repo_git import _GIT_DIFF_FLAGS, _dirty_files, _git, _git_env, _is_git_repo


def inspect_git_status(
    directory: Path,
    *,
    checkout_root: Path | None = None,
    base_sha: str | None = None,
    checkout_id: str | None = None,
) -> dict[str, Any]:
    root = checkout_root or load_workspace_repo_root(directory)
    git = root if root and _is_git_repo(root) else None
    changes = _dirty_files(git, required=True) if git else []
    counts = _git(git, "rev-list", "--count", "--left-right", "HEAD...@{upstream}") if git else None
    ahead, behind = map(int, (counts or "0 0").split())
    head_sha = (_git(git, "rev-parse", "--verify", "HEAD^{commit}") or "").strip() if git else None
    common = (
        (_git(git, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip()
        if git
        else ""
    )
    repo_identity = hashlib.sha256(common.encode("utf-8")).hexdigest()[:16] if common else None
    branch_commits: list[dict[str, str]] = []
    compare_base = base_sha
    if git and compare_base and head_sha and compare_base != head_sha:
        ns = _git(git, "diff", "--name-status", "-M", "-z", compare_base, "HEAD", "--") or ""
        parts = [p for p in ns.split("\0") if p]
        idx = 0
        while idx < len(parts):
            st = parts[idx]
            if st.startswith(("R", "C")) and idx + 2 < len(parts):
                branch_commits.append(
                    {"status": st[0], "old_path": parts[idx + 1], "path": parts[idx + 2]}
                )
                idx += 3
            elif idx + 1 < len(parts):
                branch_commits.append({"status": st[0], "path": parts[idx + 1]})
                idx += 2
            else:
                break
    return {
        "bound": root is not None,
        "is_git_repo": git is not None,
        "checkout_id": checkout_id,
        "repo_identity": repo_identity,
        "branch": (_git(git, "branch", "--show-current") or "").strip() if git else "",
        "base_sha": base_sha,
        "head_sha": head_sha or None,
        "ahead": ahead,
        "behind": behind,
        "clean": bool(git and not changes),
        "staged": [c for c in changes if c["status"][0] not in " ?"],
        "unstaged": [c for c in changes if c["status"][1] not in " ?"],
        "untracked": [c for c in changes if c["status"] == "??"],
        "branch_commits": branch_commits,
    }


def _bounded_diff(root: Path, args: list[str]) -> tuple[str, bool]:
    # Bound the pipe read itself, even for a checkout with very large patches.
    command = [
        "git",
        "-C",
        str(root),
        "-c",
        "core.fsmonitor=false",
        "--literal-pathspecs",
        "diff",
        *_GIT_DIFF_FLAGS,
        "--no-color",
        *args,
    ]
    try:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_git_env()
        ) as proc:
            deadline = Timer(5, proc.kill)
            deadline.start()
            try:
                assert proc.stdout is not None
                data = proc.stdout.read(_DIFF_LIMIT + 1)
                truncated = len(data) > _DIFF_LIMIT
                if truncated:
                    proc.kill()
                if proc.wait() and not truncated:
                    raise InvalidReferenceError("Unable to read Git diff.")
            finally:
                deadline.cancel()
    except OSError as exc:
        raise InvalidReferenceError("Unable to read Git diff.") from exc
    return data[:_DIFF_LIMIT].decode("utf-8", errors="replace"), truncated


def inspect_git_diff(
    directory: Path,
    path: str | None,
    staged: bool,
    *,
    checkout_root: Path | None = None,
    base_sha: str | None = None,
    compare: str | None = None,
    checkout_id: str | None = None,
) -> dict[str, Any]:
    root = checkout_root or load_workspace_repo_root(directory)
    if root and path is not None:
        _inspection_path(root, path)
    if not root or not _is_git_repo(root):
        return {
            "is_git_repo": False,
            "diff": "",
            "truncated": False,
            "checkout_id": checkout_id,
            "compare": compare or ("staged" if staged else "working"),
            "compare_from": None,
            "compare_to": None,
            "file_kind": "text",
            "content_fingerprint": hashlib.sha256(b"").hexdigest(),
        }
    head_sha = (_git(root, "rev-parse", "--verify", "HEAD^{commit}") or "").strip() or None
    mode = compare or ("staged" if staged else "working")
    if mode == "staged":
        flags = ["-M", "--cached"]
        compare_from, compare_to = head_sha or "HEAD", "INDEX"
    elif mode == "unstaged":
        flags = ["-M"]
        compare_from, compare_to = "INDEX", "WORKTREE"
    elif mode == "branch" and base_sha:
        flags = ["-M", base_sha, "HEAD"]
        compare_from, compare_to = base_sha, head_sha or "HEAD"
    elif mode == "untracked":
        flags = []
        compare_from, compare_to = "/dev/null", "WORKTREE"
    else:
        flags = ["-M", base_sha] if base_sha else ["-M"]
        compare_from, compare_to = (base_sha or "INDEX"), "WORKTREE"

    file_kind = "text"
    reason: str | None = None
    old_path = path
    new_path = path
    diff = ""
    truncated = False

    if mode != "untracked":
        diff, truncated = _bounded_diff(root, [*flags, "--", *([path] if path else [])])

    if path:
        target = root / path
        if target.exists() and target.is_file():
            try:
                size = target.stat().st_size
                sample = target.read_bytes()[:4096]
                if b"\x00" in sample:
                    file_kind = "binary"
                    reason = "Binary file preview omitted"
                elif size > _DIFF_LIMIT:
                    file_kind = "oversized"
                    reason = f"File exceeds diff limit ({size} bytes)"
                    truncated = True
            except OSError:
                pass
        elif "deleted file mode" in diff:
            file_kind = "deleted"
        if "Binary files " in diff and file_kind == "text":
            file_kind = "binary"
            reason = "Binary file diff"
        if "rename from " in diff:
            file_kind = "renamed"
            for ln in diff.splitlines():
                if ln.startswith("rename from "):
                    old_path = ln[len("rename from ") :].strip()
                elif ln.startswith("rename to "):
                    new_path = ln[len("rename to ") :].strip()

    if (
        mode in ("working", "unstaged", "untracked")
        and not truncated
        and (base_sha or mode == "untracked" or (path and not diff))
    ):
        data = bytearray(diff.encode("utf-8"))
        for item in _dirty_files(root, required=True):
            name = item["path"]
            if item["status"] != "??" or (path and name != path):
                continue
            if path:
                file_kind = "untracked" if file_kind == "text" else file_kind
            try:
                if file_kind == "binary":
                    patch = f"Binary untracked file: {name}\n"
                else:
                    lines = _preview(root, name).splitlines()
                    patch = f"--- /dev/null\n+++ b/{name}\n@@ -0,0 +1,{len(lines)} @@\n"
                    patch += "".join(f"+{line}\n" for line in lines)
            except (InvalidReferenceError, PermissionDeniedError, NotFoundError):
                if path:
                    if file_kind == "binary":
                        patch = f"Binary untracked file: {name}\n"
                    else:
                        file_kind = "oversized"
                        reason = "Untracked file is binary or exceeds size limit"
                        patch = f"Untracked file omitted: {name}\n"
                        truncated = True
                else:
                    patch = f"Untracked file omitted: {name}\n"
                    truncated = True
            data.extend(patch.encode("utf-8"))
            if len(data) > _DIFF_LIMIT:
                truncated = True
                break
        diff = data[:_DIFF_LIMIT].decode("utf-8", errors="ignore")

    fp_source = f"{checkout_id or 'main'}:{mode}:{compare_from}:{compare_to}:{path or ''}:{diff}"
    return {
        "is_git_repo": True,
        "checkout_id": checkout_id,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "compare": mode,
        "compare_from": compare_from,
        "compare_to": compare_to,
        "file_kind": file_kind,
        "old_path": old_path,
        "new_path": new_path,
        "reason": reason,
        "content_fingerprint": hashlib.sha256(fp_source.encode("utf-8")).hexdigest(),
        "diff": diff,
        "truncated": truncated,
    }
