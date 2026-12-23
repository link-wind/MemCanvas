"""Bounded, explicit sign-in and Antigravity account usage probes."""

import asyncio
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from memcanvas.domain.errors import InvalidReferenceError

from .account_utils import _PROBE_ERRORS
from .catalog.identity import probe_env
from .catalog.probes.process import isolated
from .runner import _terminate_group

_LOGIN = {"codex": ["login"], "agy": ["login"], "claude": ["auth", "login"], "gemini": []}
_pending = {}


def parse_usage(raw):
    windows = []

    def add(minutes, used):
        if type(minutes) is int and minutes > 0 and type(used) in (int, float) and 0 <= used <= 100:
            windows.append({"minutes": minutes, "used_percent": round(used, 2)})

    try:
        data = json.loads(raw)
    except ValueError:
        for line in raw.splitlines():
            match = re.search(r"(?i)(weekly|\d+\s*[hm])[^%\n]*?(\d+(?:\.\d+)?)\s*%", line)
            if match:
                unit, percent = match.groups()
                minutes = (
                    10080
                    if unit.lower() == "weekly"
                    else int(unit[:-1]) * (60 if unit[-1].lower() == "h" else 1)
                )
                used = float(percent)
                add(minutes, 100 - used if re.search("left|remaining", line, re.I) else used)
        return windows[:32]
    if not isinstance(data, dict):
        return []
    for item in data.get("usage", data.get("windows", [])) or []:
        if isinstance(item, dict):
            add(item.get("minutes"), item.get("used_percent"))
    for group in data.get("command", {}).get("data", data).get("groups", []):
        for bucket in group.get("buckets", []):
            minutes = {"5h": 300, "weekly": 10080}.get(bucket.get("window"))
            fraction = bucket.get("remaining_fraction")
            if type(fraction) in (float, int):
                add(minutes, 100 * (1 - fraction))
    return windows[:32]


async def quota(driver):
    try:
        async with asyncio.timeout(6):
            for args in (["usage", "--json"], ["usage"]):
                async with isolated(driver, [*driver.executable(), *args]) as peer:
                    peer.stdin.close()
                    data = bytearray()
                    while chunk := await peer.stdout.read(8192):
                        data.extend(chunk)
                        if len(data) > 65536:
                            return []
                    if not await peer.process.wait():
                        return parse_usage(data.decode(errors="replace"))
    except (*_PROBE_ERRORS, TypeError, AttributeError, OverflowError, RecursionError):
        pass
    return []


def _url(value):
    if len(value) > 16384 or not value.startswith("https://") or not value.isprintable():
        return None
    parsed = urlsplit(value)
    if not parsed.hostname or parsed.username or parsed.fragment or " " in value:
        return None
    if {
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "code",
        "client_secret",
        "api_key",
    } & {key.lower() for key in parse_qs(parsed.query)}:
        return None
    return value


async def _capture(driver, ready):
    with tempfile.TemporaryDirectory(prefix="memcanvas-sign-in-") as tmp:
        hook, url = Path(tmp) / "browser", Path(tmp) / "url"
        hook.write_text('#!/bin/sh\numask 077\nprintf "%s\\n" "$1" > "$MC_LOGIN_URL"\n')
        hook.chmod(0o700)
        from .instances import agy_cli_env

        env = agy_cli_env(driver, probe_env(driver))
        env.pop("NO_BROWSER", None)
        env.update(BROWSER=str(hook), MC_LOGIN_URL=str(url))
        process = await asyncio.create_subprocess_exec(
            *driver.executable(),
            *_LOGIN[driver.id],
            env=env,
            cwd=tmp,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=os.name == "posix",
        )
        try:
            async with asyncio.timeout(12):
                output = ""
                while True:
                    if url.exists() and url.stat().st_size <= 16385:
                        if link := _url(url.read_text().strip()):
                            break
                    try:
                        chunk = await asyncio.wait_for(process.stdout.read(8192), 0.1)
                    except TimeoutError:
                        continue
                    if not chunk:
                        if (
                            url.exists()
                            and url.stat().st_size <= 16385
                            and (link := _url(url.read_text().strip()))
                        ):
                            break
                        return
                    output = (output + chunk.decode(errors="replace"))[-32768:]
                    match = re.search(r"https://[^\s]+(?:authorize|oauth)[^\s]*?(?=\s)", output)
                    if match and (link := _url(match[0])):
                        break
            ready.set_result(link)
            async with asyncio.timeout(180):
                while await process.stdout.read(8192):
                    pass
                await process.wait()
        finally:
            await _terminate_group(process)


def signing_in(key):
    return key in _pending


async def login(driver):
    key = driver.provider_instance_id
    if driver.id not in _LOGIN or not driver.executable() or key in _pending:
        raise InvalidReferenceError("Sign-in unavailable or already active")
    ready = asyncio.get_running_loop().create_future()

    async def run():
        try:
            await _capture(driver, ready)
        except _PROBE_ERRORS:
            pass
        finally:
            _pending.pop(key, None)
            if not ready.done():
                ready.set_result(None)

    _pending[key] = asyncio.create_task(run())
    if not (url := await asyncio.shield(ready)):
        raise InvalidReferenceError("CLI did not provide a sign-in URL")
    return url
