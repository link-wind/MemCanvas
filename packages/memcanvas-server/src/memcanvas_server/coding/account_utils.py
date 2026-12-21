from __future__ import annotations

import asyncio

_PROBE_ERRORS = (OSError, ValueError, TimeoutError, RuntimeError, asyncio.IncompleteReadError)


def _label(value: object) -> str | None:
    if isinstance(value, str) and value.strip() and len(value) <= 254 and value.isprintable():
        return value.strip()
    return None
