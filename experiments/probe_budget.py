"""Persistent API spend accounting for the bounded two-model probe."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from math import isfinite
from pathlib import Path

from memcanvas_eval.runtime import (
    ChatMessage,
    CostTracker,
    LLMResponse,
    ModelPricing,
    OpenAICompatibleProvider,
    ToolSpec,
)


class ProbeLimitReached(RuntimeError):
    """A new request would exceed the authorized pilot envelope."""


MAX_PROBE_USD = 1.50
MAX_SWEEP_USD = 15.0


class ProbeBudget:
    def __init__(
        self, path: Path, limit_usd: float, *,
        max_calls: int = 196, max_limit_usd: float = MAX_PROBE_USD,
    ) -> None:
        if not isfinite(max_limit_usd) or not 0 < limit_usd <= max_limit_usd or max_calls < 1:
            raise ValueError(f"Use a positive call limit and a USD limit in (0, {max_limit_usd}].")
        self.path = path
        self.limit_usd = limit_usd
        self.max_calls = max_calls
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS requests ("
                "id INTEGER PRIMARY KEY, model TEXT, usd REAL, status TEXT)"
            )

    def reserve(self, model: str, upper_usd: float) -> int:
        if not isfinite(upper_usd) or upper_usd < 0:
            raise ValueError("The request reservation must be finite and nonnegative.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            n, spent = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(usd), 0) FROM requests WHERE status != 'cached'"
            ).fetchone()
            overrun = db.execute("SELECT 1 FROM requests WHERE status = 'overrun'").fetchone()
            if overrun or n >= self.max_calls or spent + upper_usd > self.limit_usd:
                raise ProbeLimitReached(
                    f"Probe envelope reached after {n} requests (${spent:.5f})."
                )
            cursor = db.execute(
                "INSERT INTO requests (model, usd, status) VALUES (?, ?, 'reserved')",
                (model, upper_usd),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def settle(self, request_id: int, usd: float, status: str) -> None:
        if not isfinite(usd) or usd < 0 or status not in {"cached", "metered"}:
            raise ValueError("Invalid request settlement.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT usd FROM requests WHERE id = ? AND status = 'reserved'", (request_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Request {request_id} has no outstanding reservation.")
            exceeded = usd > row[0]
            db.execute(
                "UPDATE requests SET usd = ?, status = ? WHERE id = ?",
                (usd, "overrun" if exceeded else status, request_id),
            )
        if exceeded:
            raise ProbeLimitReached(
                "Provider usage exceeded its request reservation. Pilot halted."
            )

    def totals(self) -> list[dict[str, str | int | float]]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                "SELECT model, status, COUNT(*), SUM(usd) FROM requests GROUP BY model, status"
            ).fetchall()
        return [
            dict(model=model, status=status, calls=calls, usd=usd)
            for model, status, calls, usd in rows
        ]


_TRANSIENT_MARKERS = (
    "http 429",
    "http 500",
    "http 502",
    "http 503",
    "http 504",
    "eproto",
    "econnreset",
    "timed out",
    "connection error",
    "bad gateway",
    "service unavailable",
)


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).casefold()
    if "whole output spent on reasoning" in msg:
        return False
    return any(marker in msg for marker in _TRANSIENT_MARKERS)


class MeteredProbeProvider:
    def __init__(
        self,
        provider: OpenAICompatibleProvider,
        pricing: ModelPricing,
        budget: ProbeBudget,
        *,
        output_limit: int = 4096,
        retry_reasoning: bool = True,
        transient_retries: int = 3,
    ) -> None:
        if not all(
            isfinite(rate) and rate > 0 for rate in (pricing.input_per_1m, pricing.output_per_1m)
        ) or not (isfinite(pricing.cache_read_per_1m) and pricing.cache_read_per_1m >= 0):
            raise ValueError(f"Missing input/output pricing for {provider.model}.")
        if output_limit < 1:
            raise ValueError("The model output limit must be positive.")
        self.provider = provider
        self.pricing = pricing
        self.budget = budget
        self.model = provider.model
        self.output_limit = output_limit
        self.retry_reasoning = retry_reasoning
        self.transient_retries = max(0, transient_retries)
        provider.max_retries = 0

    def generate(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
    ) -> LLMResponse:
        # Reserve without provider-cache discounts using a conservative byte count for input.
        input_units = (
            len(
                json.dumps(
                    [
                        [m.model_dump(exclude_none=True) for m in messages],
                        [t.model_dump() for t in tools],
                    ],
                    ensure_ascii=False,
                ).encode("utf-8")
            )
            + 512
        )
        try:
            return self._attempt_with_transient_retry(
                messages, tools, temperature, input_units, self.output_limit
            )
        except RuntimeError as exc:
            if not self.retry_reasoning or "whole output spent on reasoning" not in str(exc):
                raise
            return self._attempt_with_transient_retry(
                messages, tools, temperature, input_units, self.output_limit * 2
            )

    def _attempt_with_transient_retry(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        input_units: int,
        max_output_tokens: int,
    ) -> LLMResponse:
        for attempt in range(self.transient_retries + 1):
            try:
                return self._attempt(messages, tools, temperature, input_units, max_output_tokens)
            except RuntimeError as exc:
                if attempt >= self.transient_retries or not _is_transient_error(exc):
                    raise
                time.sleep(1.5 * (2**attempt))
        raise RuntimeError("Unreachable transient retry state.")

    def _attempt(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        input_units: int,
        max_output_tokens: int,
    ) -> LLMResponse:
        reservation = self.budget.reserve(
            self.model,
            (
                input_units * max(self.pricing.input_per_1m, self.pricing.cache_read_per_1m)
                + max_output_tokens * self.pricing.output_per_1m
            )
            / 1_000_000,
        )
        response = self.provider.generate(
            messages, tools, temperature=temperature, max_output_tokens=max_output_tokens
        )
        if response.cached:
            self.budget.settle(reservation, 0.0, "cached")
        elif not response.usage_estimated:
            tracker = CostTracker(
                input_cost_per_1m=self.pricing.input_per_1m,
                output_cost_per_1m=self.pricing.output_per_1m,
                cache_read_cost_per_1m=self.pricing.cache_read_per_1m,
            )
            tracker.record_llm_call(
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                cache_hit_tokens=response.cache_hit_tokens,
            )
            self.budget.settle(reservation, tracker.summary.estimated_cost_usd, "metered")
        return response
