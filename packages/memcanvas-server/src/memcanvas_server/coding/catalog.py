"""Loop-local CLI catalogs. Reading never waits for a subprocess or opens a chat."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from typing import Literal

from memcanvas.domain.errors import InvalidReferenceError
from pydantic import BaseModel

from .driver import AgentDriver, CodingAgentId, get_dialect, list_dialects
from .events import _object

PROBE_TIMEOUT = 6.0


class AgentModelOption(BaseModel):
    id: str
    label: str
    description: str | None = None
    is_default: bool
    efforts: list[str]
    default_effort: str | None


class AgentModelCatalogEntry(BaseModel):
    agent_id: CodingAgentId
    available: bool
    source: Literal["live", "fallback", "unavailable"]
    models: list[AgentModelOption]
    supports_custom_model: bool
    updated_at: str | None
    error: str | None


_FALLBACK = {
    "codex": [
        ("gpt-5.4", "GPT-5.4", ["low", "medium", "high", "xhigh"]),
        ("gpt-5.3-codex", "GPT-5.3 Codex", ["low", "medium", "high", "xhigh"]),
    ],
    "claude": [
        ("sonnet", "Claude Sonnet", ["low", "medium", "high"]),
        ("opus", "Claude Opus", ["low", "medium", "high", "max"]),
        ("haiku", "Claude Haiku", []),
    ],
    "gemini": [
        ("auto", "Auto", []),
        ("gemini-2.5-pro", "Gemini 2.5 Pro", []),
        ("gemini-2.5-flash", "Gemini 2.5 Flash", []),
    ],
}


def _string(*values):
    return next((v.strip() for v in values if isinstance(v, str) and v.strip()), None)


def _rows(value):
    if isinstance(value, list):
        for row in value:
            if isinstance(row, dict) and isinstance(row.get("options"), list):
                yield from _rows(row["options"])
            elif isinstance(row, (dict, str)):
                yield {"value": row} if isinstance(row, str) else row


def parse_models(frame: dict) -> list[AgentModelOption]:
    rows = frame.get("supportedModels") or frame.get("models") or frame.get("data")
    current = frame.get("model")
    if isinstance(rows, dict):
        current = rows.get("currentModelId")
        rows = rows.get("availableModels")
    efforts, default = [], None
    options = frame.get("configOptions")
    for option in options if isinstance(options, list) else []:
        option = _object(option)
        category = option.get("category")
        if category in (None, "other"):
            category = option.get("id")
        if category == "model" and not rows:
            rows, current = option.get("options"), option.get("currentValue")
        elif category in ("thought_level", "reasoning_effort", "effort", "thinking_level"):
            efforts, default = option.get("options"), option.get("currentValue")
    models = {}
    for row in _rows(rows):
        key = _string(row.get("modelId"), row.get("value"), row.get("id"), row.get("model"))
        if not key or row.get("hidden") or row.get("disabled"):
            continue
        levels = row.get("supportedReasoningEfforts", row.get("supportedEffortLevels", efforts))
        values = []
        if row.get("supportsEffort") is not False:
            for item in _rows(levels):
                level = _string(item.get("reasoningEffort"), item.get("value"), item.get("id"))
                if level and level not in values:
                    values.append(level)
        selected = _string(
            row.get("defaultReasoningEffort"),
            row.get("defaultEffort"),
            row.get("defaultEffortLevel"),
            default,
        )
        models[key] = AgentModelOption(
            id=key,
            label=_string(row.get("displayName"), row.get("name"), row.get("label"), key),
            description=_string(row.get("description")),
            is_default=bool(row.get("isDefault") or key == (current or "default")),
            efforts=values,
            default_effort=selected if selected in values else None,
        )
    return list(models.values())


async def _list_models(process):
    async def rpc(number, method, **params):
        request = dict(method=method, params=params)
        if number is not None:
            request["id"] = number
        process.stdin.write(json.dumps(request).encode() + b"\n")
        await process.stdin.drain()
        if number is None:
            return
        while line := await process.stdout.readline():
            reply = _object(json.loads(line))
            if reply.get("id") != number or "method" in reply:
                continue
            if "error" in reply:
                error = _object(reply["error"])
                diagnostic = str(error.get("message", "")).lower()
                if error.get("code") == 401 or any(
                    word in diagnostic for word in ("auth", "login", "logged in", "sign in")
                ):
                    raise RuntimeError("signed_out")
                raise RuntimeError(f"{method} failed")
            return _object(reply.get("result"))
        raise RuntimeError("app-server disconnected")

    await rpc(1, "initialize", clientInfo={"name": "memcanvas", "version": "0.7"})
    await rpc(None, "initialized")
    data, params = [], {}
    for number in range(2, 22):
        page = await rpc(number, "model/list", **params)
        if not isinstance(page.get("data"), list):
            raise RuntimeError("Invalid model/list response")
        data.extend(page["data"])
        if not page.get("nextCursor"):
            return parse_models({"data": data})
        params = {"cursor": page["nextCursor"]}
    raise RuntimeError("Too many model/list pages")


async def discover_codex(driver: AgentDriver, executable: list[str]):
    from .runner import _discard_stdout, _terminate_group

    with tempfile.TemporaryDirectory(prefix="memcanvas-models-") as cwd:
        env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "LANG") if key in os.environ}
        for key in (
            "HOME",
            "CODEX_HOME",
            "USERPROFILE",
            "TMPDIR",
            "TEMP",
            "TMP",
            "XDG_CACHE_HOME",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
        ):
            env[key] = cwd
        process = await asyncio.create_subprocess_exec(
            *executable,
            *driver.account_args,
            cwd=cwd,
            env=driver.process_env(env),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=os.name == "posix",
            limit=1 << 20,
        )
        try:
            async with asyncio.timeout(PROBE_TIMEOUT):
                return await _list_models(process)
        finally:
            process.stdin.close()
            drain = asyncio.create_task(_discard_stdout(process.stdout))
            try:
                await _terminate_group(process)
            finally:
                drain.cancel()
                await asyncio.gather(drain, return_exceptions=True)


type Key = tuple[str, str | None]


def _key(driver):
    return driver.id, driver.cli_override or os.environ.get(f"MEMCANVAS_{driver.id.upper()}_BIN")


class AgentModelCatalog:
    def __init__(self, ttl: float = 300):
        self.ttl = ttl
        self._cache: dict[Key, tuple[float, AgentModelCatalogEntry]] = {}
        self._pending: dict[Key, asyncio.Task] = {}

    def _store(self, key, driver, available, models=None, error=None):
        entry = AgentModelCatalogEntry(
            agent_id=driver.id,
            available=available,
            source="live" if models else "fallback" if available else "unavailable",
            models=models
            or [
                AgentModelOption(
                    id=name,
                    label=label,
                    is_default=i == 0,
                    efforts=levels,
                    default_effort="medium" if levels else None,
                )
                for i, (name, label, levels) in enumerate(_FALLBACK.get(driver.id, []))
            ],
            supports_custom_model=driver.supports_model_override
            or driver.acp_supports_model_override,
            updated_at=datetime.now(UTC).isoformat(),
            error=error,
        )
        self._cache[key] = time.monotonic() + self.ttl, entry
        return entry

    def record_live_models(self, driver: AgentDriver, frame: dict):
        if models := parse_models(frame):
            self._store(_key(driver), driver, True, models)

    async def _probe(self, key, driver, command):
        try:
            models = await discover_codex(driver, command)
            self._store(key, driver, True, models, None if models else "No models returned")
        except Exception as exc:
            # Do not return raw process output or configuration details.
            error = str(exc) if type(exc) is RuntimeError else type(exc).__name__
            self._store(key, driver, True, error=error)
        finally:
            self._pending.pop(key, None)

    def _get(self, driver, force):
        key = _key(driver)
        expires, cached = self._cache.get(key, (0, None))
        if key in self._pending or (not force and expires > time.monotonic()):
            return cached
        try:
            command = driver.executable()
        except (InvalidReferenceError, OSError):
            command = []
        if not command:
            return self._store(key, driver, False, error="not_installed")
        if driver.id != "codex":
            # ACP and Claude cannot enumerate without a session. Preserve the last
            # live listing on manual refresh while it is still fresh.
            if cached and cached.source == "live" and expires > time.monotonic():
                return cached
            return self._store(key, driver, True)
        if driver.cli_override and not force:
            return self._store(key, driver, True, error="Explicit refresh required for override")
        if not cached or not cached.available:
            cached = self._store(key, driver, True)
        self._pending[key] = asyncio.create_task(self._probe(key, driver, command))
        return cached

    async def close(self):
        tasks = list(self._pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._pending.clear()
        self._cache.clear()

    def snapshot(self, overrides: dict[str, str]) -> list[AgentModelCatalogEntry]:
        return [self._get(get_dialect(key, overrides), False) for key in list_dialects()]

    async def refresh(self, overrides: dict[str, str], agent: str | None = None):
        drivers = [get_dialect(key, overrides) for key in ([agent] if agent else list_dialects())]
        for driver in drivers:
            self._get(driver, True)
        keys = [_key(driver) for driver in drivers]
        await asyncio.gather(
            *(asyncio.shield(self._pending[k]) for k in keys if k in self._pending)
        )
        return [self._cache[k][1] for k in keys]
