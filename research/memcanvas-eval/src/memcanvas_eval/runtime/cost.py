"""Full-chain cost and telemetry accounting across all memory backends."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CostSummary(BaseModel):
    llm_calls: int = 0
    prompt_tokens: int = 0
    cache_hit_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    tool_calls: int = 0
    tool_output_tokens: int = 0
    context_tokens: int = 0
    maintenance_tokens: int = 0
    expand_calls: int = 0
    search_calls: int = 0
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    tool_breakdown: dict[str, int] = Field(default_factory=dict)

    @property
    def total_llm_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens



class CostTracker:
    """Tracks every LLM, cache-hit, reasoning, tool, context, and maintenance token."""

    def __init__(
        self,
        *,
        input_cost_per_1m: float = 0.0,
        output_cost_per_1m: float = 0.0,
        cache_read_cost_per_1m: float = 0.0,
    ) -> None:
        self.input_cost_per_1m = input_cost_per_1m
        self.output_cost_per_1m = output_cost_per_1m
        self.cache_read_cost_per_1m = cache_read_cost_per_1m
        self._summary = CostSummary()

    @property
    def summary(self) -> CostSummary:
        return self._summary.model_copy(deep=True)

    def record_llm_call(
        self,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        cache_hit_tokens: int = 0,
        reasoning_tokens: int = 0,
        latency_ms: float = 0.0,
    ) -> None:
        self._summary.llm_calls += 1
        self._summary.prompt_tokens += prompt_tokens
        self._summary.cache_hit_tokens += cache_hit_tokens
        self._summary.completion_tokens += completion_tokens
        self._summary.reasoning_tokens += reasoning_tokens
        self._summary.latency_ms += latency_ms

        billable_cache_hit = min(prompt_tokens, max(0, cache_hit_tokens))
        cache_miss_prompt = max(0, prompt_tokens - billable_cache_hit)
        cache_rate = (
            self.cache_read_cost_per_1m
            if self.cache_read_cost_per_1m > 0
            else self.input_cost_per_1m
        )
        self._summary.estimated_cost_usd += (
            cache_miss_prompt * self.input_cost_per_1m
            + billable_cache_hit * cache_rate
            + completion_tokens * self.output_cost_per_1m
        ) / 1_000_000.0

    def record_context_compile(self, estimated_tokens: int) -> None:
        self._summary.context_tokens += estimated_tokens

    def record_tool_call(
        self,
        tool_name: str,
        *,
        output_tokens: int,
        is_maintenance: bool = False,
        is_expand: bool = False,
        is_search: bool = False,
    ) -> None:
        self._summary.tool_calls += 1
        self._summary.tool_output_tokens += output_tokens
        self._summary.tool_breakdown[tool_name] = self._summary.tool_breakdown.get(tool_name, 0) + 1
        if is_maintenance:
            self._summary.maintenance_tokens += output_tokens
        if is_expand:
            self._summary.expand_calls += 1
        if is_search:
            self._summary.search_calls += 1
