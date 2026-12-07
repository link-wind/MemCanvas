"""Root .gitignore matching for project scans, including folders without Git metadata."""

import re
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path, PurePosixPath

from pathspec import GitIgnoreSpec


def root_gitignore(root: Path) -> Callable[..., bool]:
    path = root / ".gitignore"
    try:
        lines = (
            path.read_text(encoding="utf-8", errors="replace").splitlines()
            if not path.is_symlink() and path.is_file()
            else []
        )
    except OSError:
        lines = []
    try:
        spec = GitIgnoreSpec.from_lines(lines)
    except (ValueError, re.error):
        # A malformed rule should not stop the scan or discard the other rules.
        patterns = []
        for line in lines:
            with suppress(ValueError, re.error):
                patterns.extend(GitIgnoreSpec.from_lines([line]).patterns)
        spec = GitIgnoreSpec(patterns)

    def ignored(relative: str, *, directory: bool = False) -> bool:
        # Git cannot re-include a file while one of its parent directories is excluded.
        return spec.match_file(relative + ("/" if directory else "")) or any(
            spec.match_file(f"{parent.as_posix()}/")
            for parent in PurePosixPath(relative).parents
            if parent != PurePosixPath(".")
        )

    return ignored
