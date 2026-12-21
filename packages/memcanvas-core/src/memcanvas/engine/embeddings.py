"""Text embedding interface and discovery of an optional local model provider."""

from __future__ import annotations

from collections.abc import Sequence
from functools import cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import Protocol


class TextEmbedder(Protocol):
    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]: ...


@cache
def _local_provider():
    return next(iter(entry_points(group="memcanvas.embedders", name="local")), None)


def try_load_local_embedder(
    cache_dir: Path | None = None,
    *,
    local_files_only: bool = True,
    vector_cache_db: Path | None = None,
) -> TextEmbedder | None:
    """Keep lexical search available without a plugin or cached model weights."""
    try:
        provider = _local_provider()
        if provider is not None:
            return provider.load()(
                cache_dir=cache_dir,
                local_files_only=local_files_only,
                vector_cache_db=vector_cache_db,
            )
    except Exception:
        return None
    return None
