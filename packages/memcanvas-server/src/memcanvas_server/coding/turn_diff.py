"""On-demand, bounded preview for one file from a persisted coding turn."""

import subprocess
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile
from threading import Timer

from fastapi import HTTPException
from memcanvas.engine.artifacts import load_workspace_repo_root
from memcanvas.engine.repo_sync import _inspection_path, checkout_environment

from .checkout import _DIFF_FLAGS, _fingerprint, _git, _is_git_root
from .worktree import checkout_for


def turn_diff(ws, directory, run_id, path, checkout_id, manager):
    run = ws.runs.get_run(run_id)
    ws.scope.require("human", run.canvas_id, "read")
    code = run.cost.get("coding_summary") or {}
    stat = next((f for f in code.get("changed_file_stats", []) if f["path"] == path), None)
    if not stat or run.checkout_id != checkout_id:
        raise HTTPException(404, "File unavailable for this run")
    root = (
        Path(checkout_for(ws, directory, checkout_id).worktree_path)
        if checkout_id
        else load_workspace_repo_root(directory)
    )
    if not root or str(root) != code["workdir"] or not _is_git_root(root):
        raise HTTPException(409, "Repository binding changed")
    _inspection_path(root, path)
    base, head = stat["base_sha"], stat["head_sha"]
    fingerprint = stat.get("worktree_fingerprint")
    if fingerprint and _fingerprint(root / path) != fingerprint:
        raise HTTPException(409, "File changed since this turn. Review the current Git diff.")
    # A clean delivery can be reviewed even after HEAD moves. For uncommitted
    # files compare the original base to the fingerprint-checked working copy.
    before = None
    if stat.get("dirty_baseline"):
        before = manager.diff_baseline(run_id, path)
        if before is None:
            raise HTTPException(409, "Turn baseline expired. Review the current Git diff.")
        args = ["--no-index", "--", "-", "/dev/null" if fingerprint == "missing" else path]
    elif not base or (fingerprint and _git(root, "cat-file", "-e", f"{base}:{path}") is None):
        args = ["--no-index", "--", "/dev/null", path]
    else:
        args = [base, *([] if fingerprint else [head]), "--", path]
    command = [
        "git",
        "-C",
        str(root),
        "-c",
        "core.fsmonitor=false",
        "--literal-pathspecs",
        "diff",
        *_DIFF_FLAGS,
        "--no-color",
        "--no-renames",
        *args,
    ]
    with TemporaryFile() if before is not None else nullcontext() as source:
        if source is not None:
            source.write(before)
            source.seek(0)
        total, lines = _preview(command, source, args[0] == "--no-index")
    if fingerprint and _fingerprint(root / path) != fingerprint:
        raise HTTPException(409, "File changed during preview")
    return dict(
        is_git_repo=True,
        checkout_id=checkout_id,
        base_sha=base,
        head_sha=head,
        total_lines=total,
        truncated=total > len(lines),
        diff=b"\n".join(lines).decode("utf-8", errors="replace"),
    )


def _preview(command, source, no_index):
    preview = bytearray()
    total = 0
    tail = b""
    with subprocess.Popen(
        command,
        stdin=source,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**checkout_environment(), "GIT_NO_LAZY_FETCH": "1"},
    ) as proc:
        timer = Timer(10, proc.kill)
        timer.start()
        try:
            for block in iter(lambda: proc.stdout.read(65536), b""):
                total += block.count(b"\n")
                tail = block[-1:]
                if len(preview) < 65536:
                    preview.extend(block[: 65536 - len(preview)])
            if proc.wait() not in ((0, 1) if no_index else (0,)):
                raise HTTPException(409, "Unable to read turn diff")
        finally:
            timer.cancel()
    total += int(bool(tail and tail != b"\n"))
    lines = preview.split(b"\n")[: min(400, preview.count(b"\n"))]
    return total, lines
