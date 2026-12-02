"""Persistent API spend accounting for the bounded two-model probe."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from memcanvas.runtime import (
    ChatMessage,
    CostTracker,
    LLMResponse,
    ModelPricing,
    OpenAICompatibleProvider,
    ToolSpec,
)


class ProbeLimitReached(RuntimeError):
    """A new request would exceed the authorized pilot envelope."""


class ProbeBudget:
    def __init__(self, path: Path, limit_usd: float, *, max_calls: int = 196) -> None:
        if not 0 < limit_usd < 0.5:
            raise ValueError("The probe limit must be strictly between $0 and $0.50.")
        self.path = path
        self.limit_usd = limit_usd
        self.max_calls = max_calls
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS requests ("
                "id INTEGER PRIMARY KEY, model TEXT, usd REAL, status TEXT)"
            )

    def reserve(self, model: str, upper_usd: float) -> int:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            n, spent = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(usd), 0) FROM requests WHERE status != 'cached'"
            ).fetchone()
            if n >= self.max_calls or spent + upper_usd >= self.limit_usd:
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
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "UPDATE requests SET usd = ?, status = ? WHERE id = ?", (usd, status, request_id)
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


class MeteredProbeProvider:
    def __init__(
        self, provider: OpenAICompatibleProvider, pricing: ModelPricing, budget: ProbeBudget
    ) -> None:
        if pricing.input_per_1m <= 0 or pricing.output_per_1m <= 0:
            raise ValueError(f"Missing input/output pricing for {provider.model}.")
        self.provider = provider
        self.pricing = pricing
        self.budget = budget
        self.model = provider.model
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
            return self._attempt(messages, tools, temperature, input_units, 4096)
        except RuntimeError as exc:
            if "whole output spent on reasoning" not in str(exc):
                raise
            return self._attempt(messages, tools, temperature, input_units, 8192)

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
                input_units * self.pricing.input_per_1m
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
