"""Bounded UTF-8 transcript independent of the SSE replay window."""

import time


class Reasoning:
    def __init__(self):
        self.reasoning_parts: list[str] = []
        self.remaining = 32 * 1024
        self.started: float | None = None
        self.duration_ms: int | None = None

    def append(self, text: str):
        if self.started is None:
            self.started = time.monotonic()
        if self.remaining:
            data = text[: self.remaining].encode()[: self.remaining]
            self.reasoning_parts.append(data.decode(errors="ignore"))
            self.remaining -= len(data)

    def finish(self):
        if self.started is not None and self.duration_ms is None:
            self.duration_ms = round((time.monotonic() - self.started) * 1000)

    def elapsed(self):
        if self.duration_ms is not None or self.started is None:
            return self.duration_ms
        return round((time.monotonic() - self.started) * 1000)

    @property
    def text(self):
        return "".join(self.reasoning_parts)
