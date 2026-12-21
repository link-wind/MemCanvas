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
