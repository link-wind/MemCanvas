"""Stage a verified managed worktree for same-filesystem removal."""

import shutil
import uuid
from pathlib import Path

from .checkout import _git


def remove_staged(root: Path, path: Path, branch: str, head: str, registration: Path):
    checkout_id = path.name
    staged = path.with_name(f".removing-{checkout_id}-{uuid.uuid4().hex}")
    path.rename(staged)
    try:
        _git(root, "worktree", "prune", "--expire=now", required=True, timeout=60)
    except Exception:
        if registration.exists():
            staged.rename(path)
        raise
    _git(root, "update-ref", "-d", f"refs/heads/{branch}", head, required=True)
    for child in sorted(staged.iterdir(), key=lambda item: item.name == ".git"):
        if child.is_dir() and not child.is_symlink() and not child.is_junction():
            shutil.rmtree(child)
        else:
            child.unlink()
    staged.rmdir()
