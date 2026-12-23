"""Synchronous memory notifications run inside the caller's transaction."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class MemoryChangeEvent:
    canvas_id: str
    kind: Literal["tidy", "restore"]
    summary: str
    payload: dict[str, str]


MemoryChangeHook = Callable[[MemoryChangeEvent], None]
