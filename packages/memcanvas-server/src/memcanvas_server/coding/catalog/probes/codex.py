"""Read-only Codex app-server catalog. Each RPC owns stdout until its response."""

import asyncio
import time
from pathlib import Path

from ...events import _object
from ..identity import classify_codex_account, probe_env
from ..models import MAX_MODELS, _string, parse_models
from .process import Listing, ProbeError, isolated


def _cache(driver):
    try:
        home = Path(probe_env(driver).get("CODEX_HOME") or Path.home() / ".codex")
        stat = (home / "models_cache.json").stat()
        return stat.st_mtime_ns, stat.st_size, stat.st_ino
    except (OSError, RuntimeError):
        return None


async def _rpc(peer, number, method, **params):
    await peer.send(id=number, method=method, params=params)
    async for frame in peer.frames():
        if "method" in frame or frame.get("id") != number:
            continue
        if "error" in frame:
            error = _object(frame["error"])
            message = str(error.get("message", "")).lower()
            if method == "config/read":
                return {}
            if error.get("code") in (401, -32001) or any(
                word in message
                for word in (
                    "unauthorized",
                    "not authenticated",
                    "not logged in",
                    "sign in",
                    "login required",
                )
            ):
                raise ProbeError("signed_out")
            if method == "account/read" and error.get("code") == -32601:
                return {}
            raise ProbeError("rpc_error")
        if not isinstance(frame.get("result"), dict):
            raise ProbeError("invalid_response")
        return frame["result"]
    raise ProbeError("disconnected")


async def _listing(peer):
    await _rpc(peer, 1, "initialize", clientInfo={"name": "memcanvas", "version": "0.7"})
    await peer.send(method="initialized", params={})
    kind = classify_codex_account(await _rpc(peer, 2, "account/read", refreshToken=False))
    if kind == "signed_out":
        raise ProbeError("signed_out")
    # An older server may ignore config/read. A late reply has a distinct id.
    try:
        async with asyncio.timeout(1.5):
            reply = await _rpc(peer, 3, "config/read")
    except TimeoutError:
        reply = {}
    config = _object(reply.get("config", reply))
    rows, params = [], {"includeHidden": False}
    for number in range(4, 24):
        page = await _rpc(peer, number, "model/list", **params)
        if not isinstance(page.get("data"), list):
            raise ProbeError("invalid_response")
        rows.extend(page["data"])
        if len(rows) > MAX_MODELS:
            raise ProbeError("model_limit")
        if not page.get("nextCursor"):
            break
        params["cursor"] = page["nextCursor"]
    else:
        raise ProbeError("page_limit")
    return kind, config, rows


async def discover_codex(driver, command):
    before = _cache(driver)
    args = [*command, "-c", "project_root_markers=[]", "-c", "approval_policy=on-request"]
    for plugins in (["-c", "features.plugins=false"], []):
        async with isolated(
            driver, [*args, *plugins, *driver.account_args], capture_error=True
        ) as peer:
            try:
                kind, config, rows = await _listing(peer)
                break
            except (ProbeError, BrokenPipeError, ConnectionResetError) as exc:
                if not plugins or isinstance(exc, ProbeError) and str(exc) != "disconnected":
                    raise
                # Only retry explicit old-CLI flag rejection, retaining project isolation.
                async with asyncio.timeout(0.5):
                    await peer.errors
                diagnostic = peer.diagnostic.lower()
                if b"features.plugins" not in diagnostic or not any(
                    word in diagnostic
                    for word in (
                        b"unknown",
                        b"invalid",
                        b"unsupported",
                        b"unexpected",
                        b"unrecognized",
                    )
                ):
                    raise
    after = _cache(driver)
    local = _string(config.get("model_catalog_json"), config.get("modelCatalogJson"))
    if not local and (kind == "chatgpt" or (kind == "unavailable" and before)):
        if not after or (before == after and time.time_ns() - after[0] > 300_000_000_000):
            raise ProbeError("offline")
    return Listing(
        parse_models({"data": rows}, "codex"),
        _string(config.get("model")),
        _string(config.get("model_reasoning_effort"), config.get("modelReasoningEffort")),
    )
