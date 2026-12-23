"""Hidden snapshots and reversible tree transitions. Call with the repository locked."""

from __future__ import annotations

import re
import shutil
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from memcanvas.domain.errors import RunConflictError

from .checkout import _git, _git_error, _git_result, _head, _is_git_root, lock_repository
from .worktree import _branch, _check_operation, _git_dir, validate_checkout


def _scope(identifier):
    return re.sub(r"[^A-Za-z0-9_-]", "_", identifier)


def _ref(scope, ordinal):
    return f"refs/memcanvas/checkpoints/{scope}/ordinal/{ordinal}"


def snapshot(path, ref, message, *, save_index=False, seconds=8):
    deadline = time.monotonic() + seconds
    with TemporaryDirectory() as directory:
        scratch = Path(directory) / "index"
        env = {
            "GIT_INDEX_FILE": str(scratch),
            "GIT_AUTHOR_NAME": "MemCanvas",
            "GIT_COMMITTER_NAME": "MemCanvas",
            "GIT_AUTHOR_EMAIL": "checkpoint@memcanvas.local",
            "GIT_COMMITTER_EMAIL": "checkpoint@memcanvas.local",
        }

        def git(*args, optional=False, input_text=None):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Checkpoint timed out")
            result = _git_result(
                path,
                *args,
                env_extra=env,
                timeout=remaining,
                input_text=input_text,
            )
            if result.returncode:
                if optional and result.returncode == 1:
                    return None
                raise _git_error(args[0], result)
            return result.stdout.rstrip("\n")

        head = git("rev-parse", "--verify", "--quiet", "HEAD", optional=True)
        index_tree = None
        if save_index:
            # Keep staged edits independently of the workdir snapshot. Even write-tree
            # can refresh an index, so only ever run it on a disposable copy.
            index = Path(git("rev-parse", "--absolute-git-dir")) / "index"
            if index.exists():
                shutil.copyfile(index, scratch)
            else:
                git("read-tree", "--empty")
            index_tree = git("write-tree")
            scratch.unlink()
        git("read-tree", head or "--empty")
        git("add", "-A")
        tree = git("write-tree")
        commit = git(
            "-c",
            "user.name=MemCanvas",
            "-c",
            "user.email=checkpoint@memcanvas.local",
            "commit-tree",
            tree,
            *(["-p", head] if head else []),
            "-m",
            message,
        )
        # Publish both refs in one Git transaction. Never overwrite an older ordinal.
        updates = f"create {ref} {commit}\n"
        if index_tree:
            index_ref = ref.replace("/checkpoints/", "/indexes/")
            updates += f"create {index_ref} {index_tree}\n"
        git("update-ref", "--stdin", input_text=updates)
        return commit, index_tree


def capture_turn(ws, env, sid, rowid, *, post=False):
    if env.folder_only:
        return
    scope = _scope(env.checkout_id or sid)
    ordinal = rowid * 2
    ref = _ref(scope, ordinal + int(post))
    update = {}
    try:
        # Direct turns already own this lock throughout execution.
        with lock_repository(env.repo_root, wait_seconds=1) if env.checkout_id else nullcontext():
            commit, index_tree = snapshot(
                env.workdir,
                ref,
                f"memcanvas checkpoint {env.run_id}",
                save_index=not post,
            )
        if post:
            previous = ws.runs.get_run(env.run_id).config.get("checkpoint", {})
            update["checkpoint"] = {**previous, "post_ref": ref}
        else:
            update["checkpoint"] = dict(
                scope=scope,
                ordinal=ordinal,
                pre_ref=ref,
                post_ref=None,
                pre_commit=commit,
                index_tree=index_tree,
                base_head=env.base_head,
                branch=env.branch or "",
                checkout_id=env.checkout_id,
                worktree_isolated=bool(env.checkout_id),
                repo_root=str(env.repo_root),
                workdir=str(env.workdir),
            )
    except Exception as exc:
        update["checkpoint_error"] = str(exc)[:500]
    with ws.store.transaction():
        ws.runs.update_run(env.run_id, config={**ws.runs.get_run(env.run_id).config, **update})


def validate_range(ws, directory, root, runs):
    first = runs[0]
    path = root
    if not _is_git_root(root):
        raise RunConflictError("The bound repository is unavailable.")
    _check_operation(root)
    if first.checkout_id:
        record = ws.runs.get_checkout(
            first.checkout_id, repo_root=str(root), canvas_id=first.canvas_id
        )
        if record.session_id != first.session_id or record.status != "ready":
            raise RunConflictError("This worktree is no longer owned by the session.")
        path = validate_checkout(directory, record)
        _check_operation(path)
    if ws.store.db_path != ":memory:" and Path(ws.store.db_path).resolve().is_relative_to(path):
        raise RunConflictError("The checkout contains live workspace data.")
    if (_git_dir(path, "--git-dir") / "index").is_symlink():
        raise RunConflictError("Redirected Git index.")
    scope = _scope(first.checkout_id or first.session_id)
    head, branch = _head(path), _branch(path)
    for run in runs:
        cp = run.config.get("checkpoint") or {}
        ref = cp.get("pre_ref")
        if not ref:
            raise RunConflictError("Missing turn checkpoint.")
        if (
            run.checkout_id != first.checkout_id
            or cp.get("checkout_id") != first.checkout_id
            or cp.get("worktree_isolated") is not bool(first.checkout_id)
            or cp.get("scope") != scope
            or cp.get("repo_root") != str(root)
            or cp.get("workdir") != str(path)
            or cp.get("base_head") != head
            or cp.get("branch") != branch
            or not isinstance(cp.get("ordinal"), int)
            or ref != _ref(scope, cp["ordinal"])
        ):
            raise RunConflictError("Checkpoints must match the same checkout, branch and HEAD.")
        if _git(path, "cat-file", "-e", f"{ref}^{{commit}}") is None:
            raise RunConflictError("Missing turn checkpoint.")
        if _head(path, ref) != cp["pre_commit"]:
            raise RunConflictError("The checkpoint reference changed.")
        index_ref = ref.replace("/checkpoints/", "/indexes/")
        if (
            _git(path, "rev-parse", "--verify", index_ref, required=True).strip()
            != cp["index_tree"]
        ):
            raise RunConflictError("The saved index reference changed.")
        _git(path, "cat-file", "-e", f"{cp['index_tree']}^{{tree}}", required=True)
    return path, first.config["checkpoint"]


def _paths(path, *args):
    data = _git(path, *args, required=True)
    if "\ufffd" in data:
        raise RunConflictError("Cannot safely decode Git paths.")
    return set(filter(None, data.split("\0")))


def _check_paths(path, source, target):
    # read-tree --reset -u may overwrite ignored paths. Never let it do so,
    # including when a file becomes a directory or a directory becomes a file.
    ignored = _paths(path, "ls-files", "-z", "--others", "--ignored", "--exclude-standard")
    names = set()
    for tree in (source, target):
        for entry in _paths(path, "ls-tree", "-rz", tree):
            if entry.startswith("160000 "):
                raise RunConflictError("Nested Git repositories cannot be rewound safely.")
            names.add(entry.split("\t", 1)[1])
    if ignored:

        def parents(items):
            return {str(parent) for item in items for parent in Path(item).parents}

        if ignored & (names | parents(names)) or names & parents(ignored):
            raise RunConflictError("Move overlapping ignored files before restoring.")


def _apply_tree(path, source, target, scratch):
    env = {"GIT_INDEX_FILE": str(scratch)}
    for args in (
        ("read-tree", source),
        ("read-tree", "--reset", "-u", target),
        ("add", "-A"),
        ("write-tree",),
    ):
        result = _git_result(path, *args, env_extra=env, timeout=30)
        if result.returncode:
            raise _git_error(args[0], result)
    if (
        result.stdout.strip()
        != _git(path, "rev-parse", f"{target}^{{tree}}", required=True).strip()
    ):
        raise RunConflictError("Git did not restore every file.")


@contextmanager
def restore_files(path, checkpoint):
    """Stay armed through SQLite commit, including a failure at commit time."""
    ref = f"refs/memcanvas/pre-rewind/{uuid4().hex}"
    index = _git_dir(path, "--git-dir") / "index"
    target = checkpoint["pre_commit"]
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        backup = Path(tmp) / "index.backup"
        if index.exists():
            shutil.copy2(index, backup)
        snapshot(path, ref, "memcanvas pre-rewind", seconds=30)
        _check_paths(path, ref, target)
        _check_operation(path)
        try:
            _apply_tree(path, ref, target, Path(tmp) / "forward")
            _git(path, "read-tree", "--reset", checkpoint["index_tree"], required=True)
            yield ref
        except Exception as exc:
            try:
                try:
                    _apply_tree(path, target, ref, Path(tmp) / "reverse")
                finally:
                    if backup.exists():
                        shutil.copy2(backup, index)
                    else:
                        index.unlink(missing_ok=True)
            except Exception as recovery:
                message = f"Recovery incomplete. Backup: {ref}"
                if backup.exists():
                    saved = index.with_name("index.pre-rewind-" + ref.rsplit("/", 1)[1])
                    shutil.copy2(backup, saved)
                    message += f" Index: {saved}"
                raise RunConflictError(message) from recovery
            raise RunConflictError(f"Rewind failed. Restored backup {ref}.") from exc
