"""Lightweight ProviderGateway for Magpie, direct API providers, and local models.

Handles provider configuration (TOML + env/Keychain injection), Magpie `/v1/models`
capability & pricing discovery, model alias resolution, and connectivity probing.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import tomli_w
from pydantic import BaseModel, Field

from memcanvas.atomic_files import atomic_write_text
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from memcanvas.runtime.llm import (
    AnthropicProvider,
    ChatMessage,
    GeminiProvider,
    OpenAICompatibleProvider,
)
from memcanvas.runtime.protocol import ToolSpec

ProviderAdapter = Literal["openai_compat", "anthropic", "gemini"]
_PROVIDER_CLASSES = {
    "openai_compat": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "gemini": GeminiProvider,
}


class ModelPricing(BaseModel):
    input_per_1m: float = 0.0
    output_per_1m: float = 0.0
    cache_read_per_1m: float = 0.0


class ProviderConfig(BaseModel):
    name: str
    adapter: ProviderAdapter = "openai_compat"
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
        "anthropic": ProviderConfig(
            name="anthropic",
            adapter="anthropic",
            base_url=os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1"),
            api_key_env="ANTHROPIC_API_KEY",
        ),
        "gemini": ProviderConfig(
            name="gemini",
            adapter="gemini",
            base_url=os.environ.get(
                "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
            ),
            api_key_env="GEMINI_API_KEY",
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
        self.builtin_names = frozenset(self.providers)
        if providers:
            self.providers.update(providers)
        self.models: dict[str, ModelProfile] = dict(models or {})
        self.secret_overrides = dict(secret_overrides or {})
        self._discovered_cache: dict[str, dict[str, DiscoveredModel]] = {}
        self._lock = threading.RLock()

    @classmethod
    def from_toml(
        cls,
        path: str | Path,
        *,
        secret_overrides: dict[str, str] | None = None,
    ) -> ProviderGateway:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        providers = default_providers()
        for pname, pcfg in (raw.get("providers") or {}).items():
            defaults = providers[pname].model_dump(exclude={"name"}) if pname in providers else {}
            providers[pname] = ProviderConfig(name=pname, **(defaults | pcfg))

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

    def configure_provider(
        self,
        name: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        api_key_env: str | None = None,
        adapter: ProviderAdapter | None = None,
        clear_api_key: bool = False,
        persist_to: Path | None = None,
    ) -> ProviderConfig:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
            raise InvalidReferenceError("Invalid provider name.")
        if base_url is not None:
            try:
                url = urlsplit(base_url)
                valid_url = (
                    url.scheme in {"http", "https"} and url.hostname and url.username is None
                    and url.port != 0 and not re.search(r"[?#\s\\\x00-\x1f\x7f]", base_url)
                )
            except ValueError:
                valid_url = False
            if not valid_url:
                raise InvalidReferenceError("Use an HTTP(S) provider base URL without credentials.")
        if api_key_env and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", api_key_env):
            raise InvalidReferenceError("Invalid API key environment variable name.")
        with self._lock:
            prior = self.providers.get(name)
            if prior is None and base_url is None:
                raise InvalidReferenceError("A new provider requires a base URL.")
            values = prior.model_dump() if prior is not None else {"name": name}
            if base_url is not None:
                values["base_url"] = base_url.rstrip("/")
            if api_key_env is not None:
                values["api_key_env"] = api_key_env or None
            if adapter is not None:
                values["adapter"] = adapter
            cfg = ProviderConfig.model_validate(values)
            if persist_to is not None:
                persist_provider_config(persist_to, cfg)
            self.providers[name] = cfg
            if clear_api_key:
                self.secret_overrides.pop(name, None)
            elif api_key:
                self.secret_overrides[name] = api_key
            self._discovered_cache.pop(name, None)
            return cfg

    def provider_summary(self, name: str) -> dict[str, Any]:
        with self._lock:
            cfg = self.providers.get(name)
            if cfg is None:
                raise NotFoundError("Unknown provider.")
            key = cfg.resolve_api_key(self.secret_overrides)
            return {
                "name": name,
                "adapter": cfg.adapter,
                "base_url": _redact_key(cfg.base_url, key),
                "configured": bool(key),
                "source": "builtin" if name in self.builtin_names else "custom",
                "has_override_key": name in self.secret_overrides,
            }

    def discover_models(
        self,
        provider_name: str,
        *,
        timeout_seconds: float = 5.0,
        refresh: bool = False,
    ) -> dict[str, DiscoveredModel]:
        """Query `{base_url}/models`, surfacing request failures when refreshing."""
        with self._lock:
            if refresh:
                self._discovered_cache.pop(provider_name, None)
            if provider_name in self._discovered_cache:
                return self._discovered_cache[provider_name]
            cfg = self.providers[provider_name]
            key = cfg.resolve_api_key(self.secret_overrides)
        url = f"{cfg.base_url.rstrip('/')}/models"
        headers = dict(cfg.extra_headers)
        if cfg.adapter == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
        if key:
            match cfg.adapter:
                case "anthropic":
                    headers["x-api-key"] = key
                case "gemini":
                    headers["x-goog-api-key"] = key
                case "openai_compat":
                    headers["Authorization"] = f"Bearer {key}"

        models_field = "models" if cfg.adapter == "gemini" else "data"
        req = urllib.request.Request(url, headers=headers, method="GET")
        discovered: dict[str, DiscoveredModel] = {}
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as res:
                raw = json.loads(res.read().decode("utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get(models_field), list):
                raise ValueError("Invalid model discovery response.")
        except (urllib.error.URLError, TimeoutError, ValueError):
            if refresh:
                raise InvalidReferenceError("Provider model discovery failed.") from None
            return discovered

        for item in raw[models_field]:
            if not isinstance(item, dict):
                continue
            mid = item.get("name") if cfg.adapter == "gemini" else item.get("id")
            if not isinstance(mid, str):
                continue
            if cfg.adapter == "gemini":
                methods = item.get("supportedGenerationMethods")
                if isinstance(methods, list) and "generateContent" not in methods:
                    continue
                mid = mid.removeprefix("models/")
            p_raw = item.get("pricing") or {}
            pricing = ModelPricing(
                input_per_1m=float(p_raw.get("prompt", 0.0)) * 1_000_000.0,
                output_per_1m=float(p_raw.get("completion", 0.0)) * 1_000_000.0,
                cache_read_per_1m=float(p_raw.get("input_cache_read", 0.0)) * 1_000_000.0,
            )
            discovered[mid] = DiscoveredModel(
                id=mid,
                display_name=str(item.get("display_name") or item.get("displayName") or mid),
                tool_call=bool(item.get("tool_call", True)),
                reasoning=bool(item.get("reasoning", False)),
                reasoning_levels=list(item.get("reasoning_levels") or []),
                pricing=pricing,
            )
        with self._lock:
            if (
                self.providers[provider_name] is cfg
                and cfg.resolve_api_key(self.secret_overrides) == key
            ):
                self._discovered_cache[provider_name] = discovered
        return discovered

    def probe_provider(
        self,
        provider_name: str,
        *,
        model: str | None = None,
        test_tool_call: bool = False,
        timeout_seconds: float = 8.0,
    ) -> dict[str, Any]:
        start = time.monotonic()
        with self._lock:
            summary = self.provider_summary(provider_name)
            key = self.providers[provider_name].resolve_api_key(self.secret_overrides)

        result: dict[str, Any] = {
            "ok": False,
            "provider": provider_name,
            "base_url": summary["base_url"],
            "configured": summary["configured"],
            "model_count": 0,
            "sample_models": [],
            "tool_call_ok": None,
            "error": None,
        }
        try:
            models = self.discover_models(
                provider_name, timeout_seconds=timeout_seconds, refresh=True
            )
            result.update(
                ok=True,
                model_count=len(models),
                sample_models=[_redact_key(mid, key) for mid in sorted(models)[:10]],
            )
        except Exception:
            # HTTP response bodies and exception text can echo authorization credentials.
            result["error"] = "Model discovery failed. Check the provider URL and credentials."

        if test_tool_call and model:
            remaining = timeout_seconds - (time.monotonic() - start)
            try:
                if remaining <= 0:
                    raise TimeoutError
                probe = self.ping(model, provider_name=provider_name, timeout_seconds=remaining)
                result["tool_call_ok"] = bool(probe["tool_call_ok"])
                result["resolved_model_id"] = _redact_key(probe["resolved_model_id"], key)
            except Exception:
                result["tool_call_ok"] = False
            if not result["tool_call_ok"]:
                result["ok"] = False
                result["error"] = result["error"] or "Tool-call probe failed."
        result["latency_ms"] = round((time.monotonic() - start) * 1000, 1)
        return result

    def resolve(
        self,
        model_spec: str,
        *,
        provider_name: str | None = None,
        reasoning_effort: str | None = None,
        cache_dir: str | Path | None = None,
        auto_discover: bool = True,
    ) -> tuple[OpenAICompatibleProvider | AnthropicProvider | GeminiProvider, ModelProfile]:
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

        with self._lock:
            cfg = self.providers.get(profile.provider)
            if cfg is None:
                raise KeyError(
                    f"Unknown provider '{profile.provider}'. Known: {sorted(self.providers)}"
                )
            api_key = cfg.resolve_api_key(self.secret_overrides)

        if auto_discover:
            discovered = self.discover_models(profile.provider)
            matched = self._match_discovered_model(profile.model_id, discovered)
            if matched is not None:
                profile.model_id = matched.id
                profile.supports_tools = matched.tool_call
                if profile.pricing.input_per_1m == 0.0 and matched.pricing.input_per_1m > 0.0:
                    profile.pricing = matched.pricing

        client = _PROVIDER_CLASSES[cfg.adapter](
            model=profile.model_id,
            api_key=api_key,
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
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Verify live connectivity and native tool calling on the target provider/model."""
        client, profile = self.resolve(
            model_spec,
            provider_name=provider_name,
            reasoning_effort=reasoning_effort,
            auto_discover=timeout_seconds is None or provider_name in self._discovered_cache,
        )
        if timeout_seconds is not None:
            client.timeout_seconds = timeout_seconds
            client.max_retries = 0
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


def _redact_key(value: str, key: str) -> str:
    return value.replace(key, "[redacted]") if key else value


def persist_provider_config(toml_path: Path, provider: ProviderConfig) -> None:
    """Merge public metadata into a provider file without serializing credentials."""
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8")) if toml_path.exists() else {}
        providers = data.setdefault("providers", {})
        saved = providers.setdefault(provider.name, {})
        saved.update(base_url=provider.base_url, adapter=provider.adapter)
        saved["api_key_env"] = provider.api_key_env or ""
        for entry in providers.values():
            entry.pop("api_key", None)
            entry.pop("default_api_key", None)
        atomic_write_text(toml_path, tomli_w.dumps(data))
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise InvalidReferenceError("Could not save provider metadata.") from exc
