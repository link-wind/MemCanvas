"""Offline unit tests for ProviderGateway, pricing calculation, and DeepSeek reasoning fields."""

from __future__ import annotations

from pathlib import Path

from memcanvas.runtime import (
    ChatMessage,
    CostTracker,
    DiscoveredModel,
    ModelPricing,
    OpenAICompatibleProvider,
    ProviderGateway,
)


def test_provider_gateway_loads_toml_and_resolves_alias(tmp_path: Path) -> None:
    cfg = tmp_path / "providers.toml"
    cfg.write_text(
        """
[providers.magpie]
base_url = "http://127.0.0.1:3425/v1"
default_api_key = "magpie"

[models.ds_flash]
provider = "magpie"
model_id = "workbuddy/deepseek-v4.1-flash"
reasoning_effort = "none"
input_cost_per_1m = 0.15
output_cost_per_1m = 0.60
cache_read_cost_per_1m = 0.003
""",
        encoding="utf-8",
    )
    gw = ProviderGateway.from_toml(cfg)
    client, profile = gw.resolve("ds_flash", auto_discover=False)
    assert client.model == "workbuddy/deepseek-v4.1-flash"
    assert client.base_url == "http://127.0.0.1:3425/v1"
    assert client.reasoning_effort == "none"
    assert profile.pricing.input_per_1m == 0.15


def test_gateway_matches_token_reordered_magpie_model_id() -> None:
    gw = ProviderGateway()
    gw._discovered_cache["magpie"] = {
        "workbuddy/deepseek-v4.1-flash": DiscoveredModel(
            id="workbuddy/deepseek-v4.1-flash",
            display_name="DeepSeek-V4.1-Flash",
            tool_call=True,
            reasoning=True,
            reasoning_levels=["none", "low", "high", "max"],
            pricing=ModelPricing(input_per_1m=0.15, output_per_1m=0.60, cache_read_per_1m=0.003),
        )
    }
    client, profile = gw.resolve(
        "workbuddy/deepseek-flash-v4.1",
        provider_name="magpie",
        reasoning_effort="none",
        auto_discover=True,
    )
    assert client.model == "workbuddy/deepseek-v4.1-flash"
    assert profile.pricing.input_per_1m == 0.15
    assert profile.pricing.cache_read_per_1m == 0.003


def test_cost_tracker_accounts_for_cache_hits_and_reasoning_passthrough() -> None:
    tracker = CostTracker(
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
        cache_read_cost_per_1m=0.003,
    )
    tracker.record_llm_call(
        prompt_tokens=1_000_000,
        cache_hit_tokens=500_000,
        completion_tokens=100_000,
        reasoning_tokens=20_000,
    )
    s = tracker.summary
    # 0.5M * 0.15 + 0.5M * 0.003 + 0.1M * 0.60 = 0.075 + 0.0015 + 0.06 = 0.1365
    assert abs(s.estimated_cost_usd - 0.1365) < 1e-9
    assert s.cache_hit_tokens == 500_000
    assert s.reasoning_tokens == 20_000

    formatted = OpenAICompatibleProvider._format_message(
        ChatMessage(role="assistant", content="final", reasoning_content="chain of thought")
    )
    assert formatted["reasoning_content"] == "chain of thought"
