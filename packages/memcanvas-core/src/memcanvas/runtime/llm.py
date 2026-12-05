"""Unified LLM provider protocol with OpenAI-compatible client, retries, and disk cache."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field

from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.protocol import ToolSpec

_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    reasoning_content: str | None = None
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)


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


class StreamChunk(BaseModel):
    """Incremental chunk emitted by async streaming LLM providers."""

    delta_content: str = ""
    delta_reasoning: str = ""
    final_response: LLMResponse | None = None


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


class OpenAICompatibleProvider:
    """Zero-dependency OpenAI-compatible client (Magpie, DeepSeek, OpenAI, Gemini, Ollama, vLLM)."""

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
        self.api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
        self.base_url = (
            base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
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
        if cache_file is not None and cache_file.exists():
            cached_data = json.loads(cache_file.read_text(encoding="utf-8"))
            resp = LLMResponse.model_validate(cached_data)
            return resp.model_copy(update={"cached": True, "latency_ms": 0.0})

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
            tmp_file = cache_file.with_suffix(f".{threading.get_ident()}.tmp")
            tmp_file.write_text(response.model_dump_json(indent=2), encoding="utf-8")
            tmp_file.replace(cache_file)
        return response

    async def stream_generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        max_output_tokens: int | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        """Async SSE streaming completion using httpx.AsyncClient with incremental tool assembly."""
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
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

        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        t0 = time.perf_counter()
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_buffers: dict[int, dict[str, str]] = {}
        usage: dict[str, Any] = {}

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as res:
                if res.status_code >= 400:
                    err_body = (await res.aread()).decode("utf-8", errors="replace")
                    raise RuntimeError(f"LLM API HTTP {res.status_code}: {err_body}")

                async for line in res.aiter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        raise asyncio.CancelledError("Agent run cancelled during LLM stream")
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}

                    delta_content = delta.get("content") or ""
                    delta_reasoning = delta.get("reasoning_content") or ""
                    if delta_content:
                        content_parts.append(delta_content)
                    if delta_reasoning:
                        reasoning_parts.append(delta_reasoning)

                    for tc_delta in delta.get("tool_calls") or []:
                        idx = int(tc_delta.get("index", 0))
                        buf = tool_buffers.setdefault(
                            idx, {"id": f"call_{idx}", "name": "", "arguments": ""}
                        )
                        if tc_delta.get("id"):
                            buf["id"] = str(tc_delta["id"])
                        fn = tc_delta.get("function") or {}
                        if fn.get("name"):
                            buf["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            buf["arguments"] += str(fn["arguments"])

                    if delta_content or delta_reasoning:
                        yield StreamChunk(
                            delta_content=delta_content,
                            delta_reasoning=delta_reasoning,
                        )

        latency_ms = (time.perf_counter() - t0) * 1000.0
        parsed_calls: list[ToolCall] = [
            ToolCall(
                id=buf["id"],
                name=buf["name"],
                arguments=_safe_parse_tool_args(buf["arguments"]),
            )
            for _, buf in sorted(tool_buffers.items())
            if buf["name"]
        ]
        content = "".join(content_parts)
        reasoning_content = "".join(reasoning_parts) if reasoning_parts else None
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

        final_response = LLMResponse(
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
        yield StreamChunk(final_response=final_response)

    def _post_with_retries(self, payload: dict[str, Any]) -> tuple[dict[str, Any], float]:
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_seconds) as res:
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

    @staticmethod
    def _format_message(msg: ChatMessage) -> dict[str, Any]:
        out: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "tool":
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
