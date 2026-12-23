"""Provider-reported context window and token usage parsers (never hardcoded)."""

from __future__ import annotations

import re
from typing import Any

from .events import NormalizedStreamEvent, _object

_CLAUDE_1M = re.compile(r"\[1m\]$", re.I)
_CLAUDE_SUFFIX = re.compile(r"(?:\[1m\]|@[^/\s]+)$", re.I)


def positive_int(value: Any) -> int | None:
    return value if type(value) is int and value > 0 else None


def nonneg_int(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _pick_counts(source: dict[str, Any], mapping: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for src, dst in mapping.items():
        if (val := nonneg_int(source.get(src))) is not None:
            counts[dst] = val
    return counts


def codex_context_usage(params: dict[str, Any]) -> NormalizedStreamEvent | None:
    """Parse Codex App Server `thread/tokenUsage/updated`.

    `last.totalTokens` measures current context occupancy (including after
    compaction); `total` is cumulative thread spend. Never guess the window when
    `modelContextWindow` is absent.
    """
    token_usage = _object(params.get("tokenUsage"))
    last = _object(token_usage.get("last"))
    total = _object(token_usage.get("total"))
    used = positive_int(last.get("totalTokens"))
    window = positive_int(token_usage.get("modelContextWindow"))
    usage = _pick_counts(
        total or last,
        {
            "inputTokens": "input_tokens",
            "outputTokens": "output_tokens",
            "cachedInputTokens": "cache_read_input_tokens",
        },
    )
    if used and window:
        return NormalizedStreamEvent(
            kind="context_usage",
            context_tokens=used,
            context_window=window,
            usage=usage,
        )
    if usage:
        return NormalizedStreamEvent(kind="context_usage", usage=usage)
    return None


def acp_context_usage(update: dict[str, Any]) -> NormalizedStreamEvent | None:
    """Parse standard ACP `session/update` `usage_update` (`used` + `size`)."""
    used = positive_int(update.get("used"))
    window = positive_int(update.get("size"))
    meta = _object(_object(update.get("_meta")).get("antigravity"))
    turn_usage = _object(meta.get("turnUsage") or update.get("usage"))
    usage = _pick_counts(
        turn_usage,
        {
            "inputTokens": "input_tokens",
            "outputTokens": "output_tokens",
            "cachedReadTokens": "cache_read_input_tokens",
            "cachedWriteTokens": "cache_creation_input_tokens",
        },
    )
    if used and window:
        return NormalizedStreamEvent(
            kind="context_usage",
            context_tokens=used,
            context_window=window,
            usage=usage,
        )
    if usage:
        return NormalizedStreamEvent(kind="context_usage", usage=usage)
    return None


def acp_prompt_usage(result: dict[str, Any]) -> NormalizedStreamEvent | None:
    """Merge standard ACP billing with Antigravity's measured turn context."""
    meta = _object(_object(result.get("_meta")).get("antigravity"))
    gemini = _object(meta.get("geminiPromptUsage"))
    fields = {
        "inputTokens": "input_tokens",
        "input_tokens": "input_tokens",
        "outputTokens": "output_tokens",
        "output_tokens": "output_tokens",
        "cachedReadTokens": "cache_read_input_tokens",
        "cached_read_tokens": "cache_read_input_tokens",
        "cachedWriteTokens": "cache_creation_input_tokens",
        "cached_write_tokens": "cache_creation_input_tokens",
        "promptTokenCount": "input_tokens",
        "candidatesTokenCount": "output_tokens",
        "cachedContentTokenCount": "cache_read_input_tokens",
    }
    standard = _object(result.get("usage"))
    usage = _pick_counts(standard, fields) | _pick_counts(gemini, fields)
    counts = {**standard, **gemini}
    used = positive_int(
        counts.get("totalTokens")
        or counts.get("total_tokens")
        or counts.get("totalTokenCount")
        or counts.get("contextTokens")
        or counts.get("context_tokens")
    )
    window = positive_int(counts.get("contextWindow") or counts.get("context_window"))
    if not used and gemini and usage.get("input_tokens"):
        used = usage["input_tokens"] + usage.get("output_tokens", 0)
        if "promptTokenCount" not in gemini:
            used += usage.get("cache_read_input_tokens", 0)
    if used and window:
        return NormalizedStreamEvent(
            kind="context_usage", context_tokens=used, context_window=window, usage=usage
        )
    return NormalizedStreamEvent(kind="context_usage", usage=usage) if usage else None


def claude_base_model(model: str) -> str:
    return _CLAUDE_SUFFIX.sub("", model.strip()).lower()


def claude_window_hint(model: str | None) -> int | None:
    """Only an explicit `[1m]` tag reliably indicates a 1M window before result."""
    if isinstance(model, str) and _CLAUDE_1M.search(model.strip()):
        return 1_000_000
    return None


def claude_context_tokens(usage: dict[str, Any]) -> int | None:
    """Everything Claude read on that request fills the context window."""
    total = sum(
        nonneg_int(usage.get(k)) or 0
        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    return total if total > 0 else None


def claude_window_from_result(
    frame: dict[str, Any],
    init_model: str | None = None,
    response_model: str | None = None,
) -> int | None:
    """Select the main thread's real context window from Claude `result.modelUsage`."""
    by_model = _object(frame.get("modelUsage"))
    entries: list[tuple[str, int, set[str]]] = []
    for key, raw in by_model.items():
        if not isinstance(key, str) or not key.strip():
            continue
        info = _object(raw)
        window = positive_int(info.get("contextWindow"))
        if not window:
            continue
        bases = {claude_base_model(key)}
        canonical = info.get("canonicalModel")
        if isinstance(canonical, str) and canonical.strip():
            bases.add(claude_base_model(canonical))
        entries.append((key, window, bases))
    if entries:
        matching_init = (
            init_model
            if init_model
            and (
                not response_model
                or claude_base_model(init_model) == claude_base_model(response_model)
            )
            else None
        )
        pool = entries
        target = response_model or matching_init
        if target:
            target_base = claude_base_model(target)
            named = [e for e in entries if target_base in e[2]]
            if named:
                pool = named
        if matching_init:
            exact = [e for e in entries if e[0] == matching_init]
            if exact:
                pool = exact
        return max(e[1] for e in pool)
    usage = _object(frame.get("usage"))
    return positive_int(frame.get("context_window")) or positive_int(usage.get("context_window"))
