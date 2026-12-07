"""Unified LLM messages and HTTP adapters for OpenAI-compatible, Anthropic, and Gemini APIs."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Awaitable
from contextlib import aclosing
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from memcanvas.atomic_files import atomic_write_text
from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.protocol import ToolSpec

_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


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

    def _request_url(self, *, stream: bool = False) -> str:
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


class OpenAICompatibleProvider(_HTTPProvider):
    """Client for OpenAI-compatible chat completions."""

    def _request_url(self, *, stream: bool = False) -> str:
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

        url = self._request_url(stream=True)
        headers = self._request_headers()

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


async def _await_stream[T](operation: Awaitable[T], cancel_event: asyncio.Event | None) -> T:
    if cancel_event is None:
        return await operation
    request = asyncio.ensure_future(operation)
    cancelled = asyncio.create_task(cancel_event.wait())
    try:
        done, _ = await asyncio.wait((request, cancelled), return_when=asyncio.FIRST_COMPLETED)
        if request in done:
            return request.result()
        raise asyncio.CancelledError("Agent run cancelled during LLM stream")
    finally:
        pending = [task for task in (request, cancelled) if not task.done()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


class _NativeProvider(_HTTPProvider):
    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        max_output_tokens: int | None = None,
    ) -> LLMResponse:
        payload = self._build_payload(messages, tools, temperature, max_output_tokens)
        cache_file = self._cache_path({"url": self._request_url(), "request": payload})
        cached = self._cached_response(cache_file)
        if cached is not None:
            return cached
        raw, latency_ms = self._post_with_retries(payload)
        response = self._parse_response(raw, latency_ms)
        if cache_file is not None:
            atomic_write_text(cache_file, response.model_dump_json(indent=2))
        return response

    def _build_payload(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _parse_response(self, raw: dict[str, Any], latency_ms: float) -> LLMResponse:
        raise NotImplementedError

    async def _stream_frames(
        self, payload: dict[str, Any], cancel_event: asyncio.Event | None
    ) -> AsyncIterator[dict[str, Any]]:
        _check_stream_cancelled(cancel_event)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            request = client.build_request(
                "POST",
                self._request_url(stream=True),
                headers={**self._request_headers(), "Accept": "text/event-stream"},
                json=payload,
            )
            response = await _await_stream(client.send(request, stream=True), cancel_event)
            try:
                response.raise_for_status()
                lines = response.aiter_lines()
                data_lines: list[str] = []
                while True:
                    _check_stream_cancelled(cancel_event)
                    try:
                        line = await _await_stream(anext(lines), cancel_event)
                    except StopAsyncIteration:
                        break
                    _check_stream_cancelled(cancel_event)
                    if not line:
                        data_lines.clear()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].removeprefix(" ")
                    if data == "[DONE]":
                        break
                    data_lines.append(data)
                    try:
                        frame = json.loads("\n".join(data_lines))
                    except json.JSONDecodeError:
                        continue
                    data_lines.clear()
                    if isinstance(frame, dict):
                        if frame.get("error"):
                            raise RuntimeError(f"{type(self).__name__} returned a stream error")
                        yield frame
            finally:
                await response.aclose()


def _check_stream_cancelled(cancel_event: asyncio.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise asyncio.CancelledError("Agent run cancelled during LLM stream")


def _append_tool_result(
    turns: list[dict[str, Any]], block_key: str, block: dict[str, Any], grouped: bool
) -> None:
    if grouped:
        turns[-1][block_key].append(block)
    else:
        turns.append({"role": "user", block_key: [block]})


class AnthropicProvider(_NativeProvider):
    """Anthropic Messages API adapter with explicit prompt-cache breakpoints."""

    _api_key_env = "ANTHROPIC_API_KEY"
    _base_url_env = "ANTHROPIC_BASE_URL"
    _default_base_url = "https://api.anthropic.com/v1"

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
        enable_prompt_caching: bool = True,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            base_url=base_url,
            reasoning_effort=reasoning_effort,
            extra_headers=extra_headers,
            cache_dir=cache_dir,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
            max_output_tokens=max_output_tokens,
        )
        self.enable_prompt_caching = enable_prompt_caching

    def _request_url(self, *, stream: bool = False) -> str:
        return f"{self.base_url}/messages"

    def _request_headers(self) -> dict[str, str]:
        headers = super()._request_headers()
        headers["anthropic-version"] = "2023-06-01"
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _build_payload(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        systems: list[dict[str, Any]] = []
        turns: list[dict[str, Any]] = []
        static_system: dict[str, Any] | None = None
        static_prefix = True
        previous_role = None
        for message in messages:
            if message.role == "system":
                if message.content:
                    block = {"type": "text", "text": message.content}
                    systems.append(block)
                    static_prefix = static_prefix and message.cacheable_system
                    if static_prefix:
                        static_system = block
                continue
            if message.role == "tool":
                _append_tool_result(turns, "content", {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id or "call_0",
                    "content": message.content,
                }, previous_role == "tool")
            else:
                blocks: list[dict[str, Any]] = []
                if message.content:
                    blocks.append({"type": "text", "text": message.content})
                if message.role == "user":
                    blocks.extend({
                        "type": "image",
                        "source": {
                            "type": "base64", "media_type": image.mime_type,
                            "data": image.data_base64,
                        },
                    } for image in message.images)
                else:
                    blocks.extend({
                        "type": "tool_use", "id": call.id, "name": call.name,
                        "input": call.arguments,
                    } for call in message.tool_calls)
                if blocks:
                    turns.append({"role": message.role, "content": blocks})
                else:
                    continue
            previous_role = message.role

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": turns,
            "max_tokens": max_output_tokens or self.max_output_tokens or 4096,
            "temperature": temperature,
        }
        if systems:
            if self.enable_prompt_caching and static_system is not None:
                static_system["cache_control"] = {"type": "ephemeral"}
            payload["system"] = systems
        if tools:
            declarations = [
                {"name": tool.name, "description": tool.description,
                 "input_schema": tool.parameters_schema}
                for tool in tools
            ]
            if self.enable_prompt_caching:
                declarations[-1]["cache_control"] = {"type": "ephemeral"}
            payload.update(tools=declarations, tool_choice={"type": "auto"})
        return payload

    def _parse_response(self, raw: dict[str, Any], latency_ms: float) -> LLMResponse:
        text: list[str] = []
        thinking: list[str] = []
        calls: list[ToolCall] = []
        for block in raw.get("content") or []:
            match block.get("type"):
                case "text":
                    text.append(block.get("text") or "")
                case "thinking":
                    thinking.append(block.get("thinking") or "")
                case "tool_use":
                    calls.append(ToolCall(
                        id=block.get("id") or f"call_{len(calls)}",
                        name=block["name"],
                        arguments=_safe_parse_tool_args(block.get("input")),
                    ))
        usage = raw.get("usage") or {}
        cache_read = int(usage.get("cache_read_input_tokens") or 0)
        cache_create = int(usage.get("cache_creation_input_tokens") or 0)
        input_tokens = int(usage.get("input_tokens") or 0)
        return LLMResponse(
            content="".join(text),
            reasoning_content="".join(thinking) or None,
            tool_calls=calls,
            prompt_tokens=input_tokens + cache_read + cache_create,
            cache_hit_tokens=cache_read,
            completion_tokens=int(usage.get("output_tokens") or 0),
            usage_estimated=not {"input_tokens", "output_tokens"} <= usage.keys(),
            latency_ms=latency_ms,
        )

    async def stream_generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        max_output_tokens: int | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        payload = self._build_payload(messages, tools, temperature, max_output_tokens)
        payload["stream"] = True
        started = time.perf_counter()
        blocks: dict[int, dict[str, Any]] = {}
        input_deltas: dict[int, list[str]] = {}
        usage: dict[str, Any] = {}

        async with aclosing(self._stream_frames(payload, cancel_event)) as frames:
            async for frame in frames:
                index = frame.get("index", 0)
                delta_text = delta_thinking = ""
                match frame.get("type"):
                    case "message_start":
                        message = frame.get("message") or {}
                        usage.update(message.get("usage") or {})
                        blocks.update(enumerate(message.get("content") or []))
                    case "content_block_start":
                        block = frame["content_block"]
                        blocks[index] = block
                        delta_text = block.get("text") or ""
                        delta_thinking = block.get("thinking") or ""
                    case "content_block_delta":
                        delta = frame.get("delta") or {}
                        if index not in blocks:
                            continue
                        match delta.get("type"):
                            case "text_delta":
                                delta_text = delta.get("text") or ""
                                blocks[index]["text"] = blocks[index].get("text", "") + delta_text
                            case "thinking_delta":
                                delta_thinking = delta.get("thinking") or ""
                                block = blocks[index]
                                block["thinking"] = block.get("thinking", "") + delta_thinking
                            case "input_json_delta":
                                input_deltas.setdefault(index, []).append(delta["partial_json"])
                    case "content_block_stop":
                        if index in input_deltas:
                            blocks[index]["input"] = "".join(input_deltas.pop(index))
                    case "message_delta":
                        usage.update(frame.get("usage") or {})
                    case "message_stop":
                        break
                if delta_text or delta_thinking:
                    yield StreamChunk(delta_content=delta_text, delta_reasoning=delta_thinking)

        _check_stream_cancelled(cancel_event)
        for index, parts in input_deltas.items():
            blocks[index]["input"] = "".join(parts)
        raw = {"content": [blocks[index] for index in sorted(blocks)], "usage": usage}
        yield StreamChunk(final_response=self._parse_response(
            raw, (time.perf_counter() - started) * 1000.0
        ))


_GEMINI_SCHEMA_FIELDS = frozenset({
    "type", "format", "title", "description", "nullable", "enum", "items", "maxItems", "minItems",
    "properties", "required", "minProperties", "maxProperties", "minimum", "maximum", "minLength",
    "maxLength", "pattern", "example", "anyOf", "propertyOrdering", "default",
})


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field, value in schema.items():
        if field not in _GEMINI_SCHEMA_FIELDS:
            continue
        if field == "properties" and isinstance(value, dict):
            result[field] = {
                name: _gemini_schema(child) if isinstance(child, dict) else {}
                for name, child in value.items()
            }
        elif field == "items" and isinstance(value, dict):
            result[field] = _gemini_schema(value)
        elif field == "anyOf" and isinstance(value, list):
            result[field] = [_gemini_schema(child) for child in value if isinstance(child, dict)]
        else:
            result[field] = value
    return result


def _gemini_tool_result(content: str) -> dict[str, Any]:
    try:
        value = json.loads(content)
    except json.JSONDecodeError:
        value = None
    return value if isinstance(value, dict) else {"result": content}


class GeminiProvider(_NativeProvider):
    """Gemini generateContent and streamGenerateContent API adapter."""

    _api_key_env = "GEMINI_API_KEY"
    _base_url_env = "GEMINI_BASE_URL"
    _default_base_url = "https://generativelanguage.googleapis.com/v1beta"

    def _request_url(self, *, stream: bool = False) -> str:
        model = quote(self.model.removeprefix("models/"), safe="")
        method = "streamGenerateContent?alt=sse" if stream else "generateContent"
        return f"{self.base_url}/models/{model}:{method}"

    def _request_headers(self) -> dict[str, str]:
        headers = super()._request_headers()
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        return headers

    def _build_payload(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        systems: list[dict[str, str]] = []
        turns: list[dict[str, Any]] = []
        call_names: dict[str, str] = {}
        previous_role = None
        for message in messages:
            if message.role == "system":
                if message.content:
                    systems.append({"text": message.content})
                continue
            if message.role == "tool":
                name = message.name or call_names.get(message.tool_call_id or "", "")
                _append_tool_result(turns, "parts", {
                    "functionResponse": {
                        "name": name or message.tool_call_id or "call_0",
                        "response": _gemini_tool_result(message.content),
                    },
                }, previous_role == "tool")
            else:
                parts: list[dict[str, Any]] = []
                if message.content:
                    parts.append({"text": message.content})
                role = "user" if message.role == "user" else "model"
                if role == "user":
                    parts.extend({
                        "inlineData": {"mimeType": image.mime_type, "data": image.data_base64},
                    } for image in message.images)
                else:
                    for call in message.tool_calls:
                        call_names[call.id] = call.name
                        part = {"functionCall": {"name": call.name, "args": call.arguments}}
                        if call.thought_signature:
                            part["thoughtSignature"] = call.thought_signature
                        parts.append(part)
                if parts:
                    turns.append({"role": role, "parts": parts})
                else:
                    continue
            previous_role = message.role

        generation: dict[str, Any] = {"temperature": temperature}
        limit = max_output_tokens if max_output_tokens is not None else self.max_output_tokens
        if limit is not None:
            generation["maxOutputTokens"] = limit
        payload: dict[str, Any] = {"contents": turns, "generationConfig": generation}
        if systems:
            payload["systemInstruction"] = {"parts": systems}
        if tools:
            payload["tools"] = [{"functionDeclarations": [
                {"name": tool.name, "description": tool.description,
                 "parameters": _gemini_schema(tool.parameters_schema)}
                for tool in tools
            ]}]
        return payload

    @staticmethod
    def _parts(raw: dict[str, Any]) -> list[dict[str, Any]]:
        candidates = raw.get("candidates") or []
        if not candidates:
            return []
        return (candidates[0].get("content") or {}).get("parts") or []

    def _parse_response(self, raw: dict[str, Any], latency_ms: float) -> LLMResponse:
        return self._response(
            self._parts(raw), raw.get("usageMetadata") or {}, latency_ms
        )

    @staticmethod
    def _response(
        parts: list[dict[str, Any]], usage: dict[str, Any], latency_ms: float
    ) -> LLMResponse:
        text: list[str] = []
        thinking: list[str] = []
        calls: list[ToolCall] = []
        for part in parts:
            if part.get("text"):
                (thinking if part.get("thought") else text).append(part["text"])
            call = part.get("functionCall")
            if call and call.get("name"):
                calls.append(ToolCall(
                    id=call.get("id") or f"call_{len(calls)}",
                    name=call["name"],
                    arguments=_safe_parse_tool_args(call.get("args")),
                    thought_signature=part.get("thoughtSignature"),
                ))
        thoughts = int(usage.get("thoughtsTokenCount") or 0)
        return LLMResponse(
            content="".join(text),
            reasoning_content="".join(thinking) or None,
            tool_calls=calls,
            prompt_tokens=int(usage.get("promptTokenCount") or 0),
            cache_hit_tokens=int(usage.get("cachedContentTokenCount") or 0),
            completion_tokens=int(usage.get("candidatesTokenCount") or 0) + thoughts,
            reasoning_tokens=thoughts,
            usage_estimated="promptTokenCount" not in usage,
            latency_ms=latency_ms,
        )

    async def stream_generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        max_output_tokens: int | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        payload = self._build_payload(messages, tools, temperature, max_output_tokens)
        started = time.perf_counter()
        parts: list[dict[str, Any]] = []
        usage: dict[str, Any] = {}
        async with aclosing(self._stream_frames(payload, cancel_event)) as frames:
            async for frame in frames:
                usage.update(frame.get("usageMetadata") or {})
                new_parts = self._parts(frame)
                parts.extend(new_parts)
                delta_text = "".join(p.get("text") or "" for p in new_parts if not p.get("thought"))
                delta_thought = "".join(p.get("text") or "" for p in new_parts if p.get("thought"))
                if delta_text or delta_thought:
                    yield StreamChunk(delta_content=delta_text, delta_reasoning=delta_thought)

        _check_stream_cancelled(cancel_event)
        yield StreamChunk(final_response=self._response(
            parts, usage, (time.perf_counter() - started) * 1000.0
        ))
