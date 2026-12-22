"""Discover account-scoped models without opening a chat session."""

import asyncio
import json
from functools import partial
from pathlib import Path

from ..identity import _read
from ..models import MAX_MODELS, _string, parse_models
from .process import MAX_FRAME, Listing, ProbeError, isolated


def _configured_model(env):
    if env.get("ANTIGRAVITY_HOME") or env.get("AGY_HOME"):
        return None
    home = Path(env.get("HOME") or env.get("USERPROFILE") or Path.home())
    data = _read(home / ".gemini/antigravity-cli/settings.json", MAX_FRAME)
    if not data or len(data) > MAX_FRAME:
        return None
    try:
        settings = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return None
    return _string(settings.get("model")) if isinstance(settings, dict) else None


def _check_login(driver, text):
    if driver.login_error(text) or "agy login" in text.lower():
        raise ProbeError("signed_out")


async def _read_rows(peer, driver):
    rows = []
    while line := await peer.stdout.readline():
        text = line.decode(errors="replace")
        _check_login(driver, text)
        fields = text.rstrip("\r\n").split("\t")
        if len(fields) != 2:
            continue
        key, label = (s.strip() for s in fields)
        if key and label and key.isprintable() and label.isprintable() and not key.startswith("-"):
            rows.append({"id": key, "name": label})
            if len(rows) > MAX_MODELS:
                raise ProbeError("model_limit")
    return rows


async def discover_agy(driver, command):
    async with isolated(
        driver, [*command, "models"], capture_error=True, check_error=partial(_check_login, driver)
    ) as peer:
        peer.stdin.close()
        # An OAuth prompt on stderr can leave stdout open indefinitely.
        reader = asyncio.create_task(_read_rows(peer, driver))
        try:
            rows, _ = await asyncio.gather(reader, peer.errors)
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        if await peer.process.wait():
            raise ProbeError("process_failed")
        return Listing(
            parse_models({"data": rows}, "agy"), configured_model=_configured_model(peer.env)
        )
