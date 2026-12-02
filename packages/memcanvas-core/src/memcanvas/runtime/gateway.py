"""Lightweight ProviderGateway for Magpie, direct API providers, and local models.

Handles provider configuration (TOML + env/Keychain injection), Magpie `/v1/models`
capability & pricing discovery, model alias resolution, and connectivity probing.
"""

from __future__ import annotations

import json
import os
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from memcanvas.runtime.llm import ChatMessage, OpenAICompatibleProvider
from memcanvas.runtime.protocol import ToolSpec


class ModelPricing(BaseModel):
    input_per_1m: float = 0.0
    output_per_1m: float = 0.0
    cache_read_per_1m: float = 0.0


class ProviderConfig(BaseModel):
    name: str
    adapter: Literal["openai_compat"] = "openai_compat"
    base_url: str
    api_key_env: str | None = None
    default_api_key: str | None = None
    timeout_seconds: float = 120.0
    max_retries: int = 3
    extra_headers: dict[str, str] = Field(default_factory=dict)

    def resolve_api_key(self, secret_overrides: dict[str, str] | None = None) -> str:
        if secret_overrides and self.name in secret_overrides:
            return secret_overrides[self.name]
        if self.api_key_env:
            env_val = os.environ.get(self.api_key_env)
            if env_val:
                return env_val
        return self.default_api_key or ""


class ModelProfile(BaseModel):
    alias: str
    provider: str
    model_id: str
    reasoning_effort: str | None = None
    supports_tools: bool = True
    pricing: ModelPricing = Field(default_factory=ModelPricing)


class DiscoveredModel(BaseModel):
    id: str
    display_name: str = ""
    tool_call: bool = True
    reasoning: bool = False
    reasoning_levels: list[str] = Field(default_factory=list)
    pricing: ModelPricing = Field(default_factory=ModelPricing)


def default_providers() -> dict[str, ProviderConfig]:
    return {
        "magpie": ProviderConfig(
            name="magpie",
            base_url=os.environ.get("MAGPIE_BASE_URL", "http://127.0.0.1:3425/v1"),
            api_key_env="MAGPIE_API_KEY",
            default_api_key="magpie",
            timeout_seconds=120.0,
            max_retries=3,
        ),
        "deepseek": ProviderConfig(
            name="deepseek",
            base_url="https://api.deepseek.com/v1",
            api_key_env="DEEPSEEK_API_KEY",
        ),
        "openai": ProviderConfig(
            name="openai",
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key_env="OPENAI_API_KEY",
        ),
        "ollama": ProviderConfig(
            name="ollama",
            base_url=os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1"),
            default_api_key="ollama",
        ),
    }


class ProviderGateway:
    """Thin routing & capability gateway shared by research CLI and future Tauri v2 client."""

    def __init__(
        self,
        *,
        providers: dict[str, ProviderConfig] | None = None,
        models: dict[str, ModelProfile] | None = None,
        secret_overrides: dict[str, str] | None = None,
    ) -> None:
        self.providers: dict[str, ProviderConfig] = default_providers()
        if providers:
            self.providers.update(providers)
        self.models: dict[str, ModelProfile] = dict(models or {})
        self.secret_overrides = dict(secret_overrides or {})
        self._discovered_cache: dict[str, dict[str, DiscoveredModel]] = {}

    @classmethod
    def from_toml(
        cls,
        path: str | Path,
        *,
        secret_overrides: dict[str, str] | None = None,
    ) -> ProviderGateway:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        providers: dict[str, ProviderConfig] = {}
        for pname, pcfg in (raw.get("providers") or {}).items():
            providers[pname] = ProviderConfig(name=pname, **pcfg)

        models: dict[str, ModelProfile] = {}
        for alias, mcfg in (raw.get("models") or {}).items():
            pricing = ModelPricing(
                input_per_1m=float(mcfg.get("input_cost_per_1m", 0.0)),
                output_per_1m=float(mcfg.get("output_cost_per_1m", 0.0)),
                cache_read_per_1m=float(mcfg.get("cache_read_cost_per_1m", 0.0)),
            )
            models[alias] = ModelProfile(
                alias=alias,
                provider=mcfg["provider"],
                model_id=mcfg["model_id"],
                reasoning_effort=mcfg.get("reasoning_effort"),
                supports_tools=bool(mcfg.get("supports_tools", True)),
                pricing=pricing,
            )
        return cls(providers=providers, models=models, secret_overrides=secret_overrides)

    def discover_models(
        self,
        provider_name: str,
        *,
        timeout_seconds: float = 5.0,
    ) -> dict[str, DiscoveredModel]:
        """Query `{base_url}/models` to auto-discover model IDs, capabilities, and pricing."""
        if provider_name in self._discovered_cache:
            return self._discovered_cache[provider_name]
        cfg = self.providers[provider_name]
        url = f"{cfg.base_url.rstrip('/')}/models"
        headers = dict(cfg.extra_headers)
        key = cfg.resolve_api_key(self.secret_overrides)
        if key:
            headers["Authorization"] = f"Bearer {key}"

        req = urllib.request.Request(url, headers=headers, method="GET")
        discovered: dict[str, DiscoveredModel] = {}
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as res:
                raw = json.loads(res.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return discovered

        for item in raw.get("data") or []:
            mid = item.get("id")
            if not isinstance(mid, str):
                continue
            p_raw = item.get("pricing") or {}
            pricing = ModelPricing(
                input_per_1m=float(p_raw.get("prompt", 0.0)) * 1_000_000.0,
                output_per_1m=float(p_raw.get("completion", 0.0)) * 1_000_000.0,
                cache_read_per_1m=float(p_raw.get("input_cache_read", 0.0)) * 1_000_000.0,
            )
            discovered[mid] = DiscoveredModel(
                id=mid,
                display_name=str(item.get("display_name") or mid),
                tool_call=bool(item.get("tool_call", True)),
                reasoning=bool(item.get("reasoning", False)),
                reasoning_levels=list(item.get("reasoning_levels") or []),
                pricing=pricing,
            )
        self._discovered_cache[provider_name] = discovered
        return discovered

    def resolve(
        self,
        model_spec: str,
        *,
        provider_name: str | None = None,
        reasoning_effort: str | None = None,
        cache_dir: str | Path | None = None,
        auto_discover: bool = True,
    ) -> tuple[OpenAICompatibleProvider, ModelProfile]:
        """Resolve an alias or raw model ID into a configured client and pricing profile."""
        if model_spec in self.models:
            profile = self.models[model_spec].model_copy(deep=True)
            if provider_name is not None:
                profile.provider = provider_name
        else:
            chosen_provider = provider_name or "magpie"
            profile = ModelProfile(
                alias=model_spec,
                provider=chosen_provider,
                model_id=model_spec,
            )

        if reasoning_effort is not None:
            profile.reasoning_effort = reasoning_effort

        if profile.provider not in self.providers:
            raise KeyError(
                f"Unknown provider '{profile.provider}'. Known: {sorted(self.providers)}"
            )
        cfg = self.providers[profile.provider]

        if auto_discover:
            discovered = self.discover_models(profile.provider)
            matched = self._match_discovered_model(profile.model_id, discovered)
            if matched is not None:
                profile.model_id = matched.id
                profile.supports_tools = matched.tool_call
                if profile.pricing.input_per_1m == 0.0 and matched.pricing.input_per_1m > 0.0:
                    profile.pricing = matched.pricing

        client = OpenAICompatibleProvider(
            model=profile.model_id,
            api_key=cfg.resolve_api_key(self.secret_overrides),
            base_url=cfg.base_url,
            reasoning_effort=profile.reasoning_effort,
            extra_headers=cfg.extra_headers,
            cache_dir=cache_dir,
            timeout_seconds=cfg.timeout_seconds,
            max_retries=cfg.max_retries,
        )
        return client, profile

    def ping(
        self,
        model_spec: str,
        *,
        provider_name: str | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        """Verify live connectivity and native tool calling on the target provider/model."""
        client, profile = self.resolve(
            model_spec,
            provider_name=provider_name,
            reasoning_effort=reasoning_effort,
            auto_discover=True,
        )
        probe_tool = ToolSpec(
            name="echo_status",
            description="Echo a status token to verify function calling.",
            parameters_schema={
                "type": "object",
                "properties": {"status": {"type": "string"}},
                "required": ["status"],
            },
        )
        resp = client.generate(
            [
                ChatMessage(
                    role="user",
                    content=(
                        'Call tool echo_status with {"status": "ok"}. Do not write anything else.'
                    ),
                )
            ],
            [probe_tool],
            temperature=0.0,
        )
        return {
            "provider": profile.provider,
            "resolved_model_id": profile.model_id,
            "reasoning_effort": profile.reasoning_effort,
            "pricing_per_1m": profile.pricing.model_dump(),
            "tool_call_ok": len(resp.tool_calls) > 0 and resp.tool_calls[0].name == "echo_status",
            "tool_calls": [tc.model_dump() for tc in resp.tool_calls],
            "content": resp.content,
            "prompt_tokens": resp.prompt_tokens,
            "completion_tokens": resp.completion_tokens,
            "cache_hit_tokens": resp.cache_hit_tokens,
            "latency_ms": round(resp.latency_ms, 1),
        }

    @staticmethod
    def _match_discovered_model(
        requested_id: str,
        discovered: dict[str, DiscoveredModel],
    ) -> DiscoveredModel | None:
        if requested_id in discovered:
            return discovered[requested_id]
        # Tolerate minor token-order variations like "workbuddy/deepseek-flash-v4.1"
        req_tokens = set(
            requested_id.lower().replace(".", "-").replace("_", "-").replace("/", "-").split("-")
        )
        if "/" in requested_id:
            req_prefix = requested_id.split("/", 1)[0].lower()
        else:
            req_prefix = ""
        for mid, meta in discovered.items():
            if req_prefix and not mid.lower().startswith(f"{req_prefix}/"):
                continue
            cand_tokens = set(
                mid.lower().replace(".", "-").replace("_", "-").replace("/", "-").split("-")
            )
            if req_tokens == cand_tokens:
                return meta
        return None
