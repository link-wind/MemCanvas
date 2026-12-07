"""Persistent workspace memory (`MEMORY.md`) inspired by Codex AGENTS.md & dsh-auto-memory."""

from __future__ import annotations

from pathlib import Path

from memcanvas.atomic_files import atomic_write_text

DEFAULT_MEMORY_MAX_CHARS = 2600


def memory_file_path(workspace_dir: Path) -> Path:
    return workspace_dir / "MEMORY.md"


def read_workspace_memory(
    workspace_dir: Path, *, max_chars: int | None = DEFAULT_MEMORY_MAX_CHARS
) -> str:
    """Read workspace memory, optionally bounding the text for agent context."""
    path = memory_file_path(workspace_dir)
    if not path.is_file():
        return ""
    raw = path.read_bytes().decode("utf-8", errors="replace")
    if max_chars is None:
        return raw
    raw = raw.strip()
    if not raw:
        return ""
    if len(raw) <= max_chars:
        return raw
    return raw[:max_chars].rstrip() + "\n… (truncated)"


def append_workspace_memory(
    workspace_dir: Path,
    *,
    category: str,
    note: str,
) -> tuple[bool, Path]:
    """Append a normalized preference/rule bullet to `workspace_dir/MEMORY.md` idempotently."""
    cleaned_note = " ".join(note.split()).strip()
    if not cleaned_note:
        raise ValueError("Memory note cannot be empty")
    cleaned_cat = " ".join(category.split()).strip() or "Preference"
    bullet = f"- [{cleaned_cat}] {cleaned_note}"

    path = memory_file_path(workspace_dir)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        existing_text = path.read_text(encoding="utf-8", errors="replace")
        existing_lines = [ln.strip() for ln in existing_text.splitlines()]
        if bullet in existing_lines:
            return False, path
        prefix = existing_text.rstrip()
        updated = f"{prefix}\n{bullet}\n" if prefix else f"# Workspace Memory\n\n{bullet}\n"
    else:
        updated = f"# Workspace Memory\n\n{bullet}\n"
    atomic_write_text(path, updated)
    return True, path


def write_workspace_memory(workspace_dir: Path, content: str) -> Path:
    """Replace the workspace memory with the supplied Markdown."""
    path = memory_file_path(workspace_dir)
    atomic_write_text(path, content)
    return path
