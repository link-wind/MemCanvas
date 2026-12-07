"""Atomic replacements for local UTF-8 configuration and Markdown files."""

from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as temp:
            temp_path = Path(temp.name)
            temp.write(content)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
