"""Unified LLM messages and HTTP adapters for OpenAI-compatible, Anthropic, and Gemini APIs."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

from memcanvas.atomic_files import atomic_write_text
from memcanvas.engine.composition import estimate_tokens
from pydantic import BaseModel, Field

from memcanvas_eval.runtime.protocol import ToolSpec

_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


def is_loopback_endpoint(url: str) -> bool:
    """Local gateways must not be sent through the user's system HTTP proxy."""
    return urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}


def open_provider_request(request: urllib.request.Request, *, timeout: float):
    if is_loopback_endpoint(request.full_url):
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return direct.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    thought_signature: str | None = None


class ImageAttachmentInput(BaseModel):
    mime_type: str
    data_base64: str
    label: str = ""
    source_uri: str = ""


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    reasoning_content: str | None = None
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    images: list[ImageAttachmentInput] = Field(default_factory=list)
    cacheable_system: bool = Field(default=True, exclude=True)


class LLMResponse(BaseModel):
    content: str = ""
    reasoning_content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    prompt_tokens: int = 0
    cache_hit_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: float = 0.0
    cached: bool = False
    usage_estimated: bool = False


class LLMProvider(Protocol):
    model: str

    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
    ) -> LLMResponse: ...


def _safe_parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if not isinstance(raw_args, str):
        return {}
    cleaned = raw_args.strip()
    if not cleaned:
        return {}
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(cleaned[start : end + 1])
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}
        return {}


class _HTTPProvider:
    _api_key_env = "OPENAI_API_KEY"
    _base_url_env = "OPENAI_BASE_URL"
    _default_base_url = "https://api.openai.com/v1"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        reasoning_effort: str | None = None,
        extra_headers: dict[str, str] | None = None,
        cache_dir: str | Path | None = None,
        timeout_seconds: float = 120.0,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.0,
        max_output_tokens: int | None = None,
    ) -> None:
        self.model = model
        self.api_key = api_key if api_key is not None else os.environ.get(self._api_key_env, "")
        self.base_url = (
            base_url or os.environ.get(self._base_url_env, self._default_base_url)
        ).rstrip("/")
        self.reasoning_effort = reasoning_effort
        self.extra_headers = dict(extra_headers or {})
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, max_retries)
        self.retry_backoff_seconds = retry_backoff_seconds
        self.max_output_tokens = max_output_tokens
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _request_url(self) -> str:
        raise NotImplementedError

    def _request_headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json", **self.extra_headers}

    def _cached_response(self, cache_file: Path | None) -> LLMResponse | None:
        if cache_file is not None and cache_file.exists():
            response = LLMResponse.model_validate_json(cache_file.read_text(encoding="utf-8"))
            return response.model_copy(update={"cached": True, "latency_ms": 0.0})
        return None

    def _post_with_retries(self, payload: dict[str, Any]) -> tuple[dict[str, Any], float]:
        url = self._request_url()
        headers = self._request_headers()
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
            t0 = time.perf_counter()
            try:
                with open_provider_request(req, timeout=self.timeout_seconds) as res:
                    raw = json.loads(res.read().decode("utf-8"))
                return raw, (time.perf_counter() - t0) * 1000.0
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                last_exc = RuntimeError(f"LLM API HTTP {exc.code}: {err_body}")
                if exc.code not in _RETRYABLE_STATUS or attempt == self.max_retries:
                    raise last_exc from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                last_exc = RuntimeError(f"LLM API network error: {exc}")
                if attempt == self.max_retries:
                    raise last_exc from exc
            time.sleep(self.retry_backoff_seconds * (2**attempt))

        raise last_exc or RuntimeError("LLM API request failed")

    def _cache_path(self, payload: dict[str, Any]) -> Path | None:
        if self.cache_dir is None:
            return None
        key_obj = {"base_url": self.base_url, "payload": payload}
        digest = hashlib.sha256(
            json.dumps(key_obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        return self.cache_dir / f"{digest}.json"


class OpenAICompatibleProvider(_HTTPProvider):
    """Client for OpenAI-compatible chat completions."""

    def _request_url(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _request_headers(self) -> dict[str, str]:
        headers = super()._request_headers()
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        max_output_tokens: int | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "messages": [self._format_message(m) for m in messages],
        }
        if self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort
        output_limit = (
            max_output_tokens if max_output_tokens is not None else self.max_output_tokens
        )
        if output_limit is not None:
            payload["max_tokens"] = output_limit
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters_schema,
                    },
                }
                for t in tools
            ]
            payload["tool_choice"] = "auto"

        cache_file = self._cache_path(payload)
        cached = self._cached_response(cache_file)
        if cached is not None:
            return cached

        raw, latency_ms = self._post_with_retries(payload)

        choice = raw["choices"][0]["message"]
        parsed_calls: list[ToolCall] = []
        for idx, tc in enumerate(choice.get("tool_calls") or []):
            fn = tc.get("function", {})
            parsed_calls.append(
                ToolCall(
                    id=tc.get("id", f"call_{idx}"),
                    name=fn["name"],
                    arguments=_safe_parse_tool_args(fn.get("arguments", "{}")),
                )
            )

        usage = raw.get("usage") or {}
        content = choice.get("content") or ""
        reasoning_content = choice.get("reasoning_content")
        prompt_tokens = int(
            usage.get("prompt_tokens")
            or estimate_tokens(json.dumps(payload["messages"], ensure_ascii=False))
        )
        completion_tokens = int(
            usage.get("completion_tokens")
            or estimate_tokens(content + json.dumps([c.model_dump() for c in parsed_calls]))
        )
        prompt_details = usage.get("prompt_tokens_details") or {}
        completion_details = usage.get("completion_tokens_details") or {}
        cache_hit_tokens = int(
            usage.get("prompt_cache_hit_tokens") or prompt_details.get("cached_tokens") or 0
        )
        reasoning_tokens = int(completion_details.get("reasoning_tokens") or 0)

        response = LLMResponse(
            content=content,
            reasoning_content=reasoning_content,
            tool_calls=parsed_calls,
            prompt_tokens=prompt_tokens,
            cache_hit_tokens=cache_hit_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_ms=latency_ms,
            usage_estimated=not {"prompt_tokens", "completion_tokens"} <= usage.keys(),
        )
        if cache_file is not None:
            atomic_write_text(cache_file, response.model_dump_json(indent=2))
        return response

    @staticmethod
    def _format_message(msg: ChatMessage) -> dict[str, Any]:
        out: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "user" and msg.images:
            content = [{"type": "text", "text": msg.content}] if msg.content else []
            out["content"] = content + [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{img.mime_type};base64,{img.data_base64}"},
                }
                for img in msg.images
            ]
        elif msg.role == "tool":
            out["tool_call_id"] = msg.tool_call_id or "call_0"
            if msg.name:
                out["name"] = msg.name
        elif msg.role == "assistant":
            if msg.reasoning_content is not None:
                out["reasoning_content"] = msg.reasoning_content
            if msg.tool_calls:
                out["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                        },
                    }
                    for tc in msg.tool_calls
                ]
        return out
