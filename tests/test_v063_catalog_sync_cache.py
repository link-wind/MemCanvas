"""Disposable catalog state, real SQLite and the workspace revision stream."""

import asyncio
import os
import sqlite3
import stat
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from itertools import repeat
from multiprocessing import get_context
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding.catalog import AgentModelCatalog, parse_models, persistence, service
from memcanvas_server.coding.catalog.identity import catalog_identity
from memcanvas_server.coding.catalog.probes.process import Listing, ProbeError
from memcanvas_server.coding.driver import get_dialect
from memcanvas_server.runtime.event_bus import WebSocketEventHub
from test_c0_multi_cli_catalog import CATALOG


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in ("HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME", "AGY_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    for key in (
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTIGRAVITY_HOME",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "secret-never-save")
    for agent in ("codex", "claude", "gemini", "agy"):
        monkeypatch.setenv(f"MEMCANVAS_{agent.upper()}_BIN", sys.executable)

    async def fake(driver, command):
        return listing(driver.id)

    for agent in service._PROBES:
        monkeypatch.setitem(service._PROBES, agent, fake)


def listing(model):
    return Listing(parse_models({"models": [model]}), model, "medium")


def cache():
    return Path(os.environ["MEMCANVAS_MODEL_CACHE_PATH"])


def refresh(catalog, key="codex"):
    return asyncio.run(catalog.refresh({}, key))[0]


def test_hydrate_permissions_privacy_and_signed_out(tmp_path, monkeypatch):
    (tmp_path / "auth.json").write_text('{"email":"private@example.org","token":"a-secret"}')
    first = refresh(AgentModelCatalog())
    assert first.status == "ready"
    path = cache()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    for value in (
        "secret-never-save",
        "private@example.org",
        "a-secret",
        str(tmp_path),
        sys.executable,
    ):
        assert value.encode() not in path.read_bytes()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    events = []
    other = AgentModelCatalog(publish=events.append)
    row = other.snapshot({}, "codex")[0]
    assert row.source == "cached" and row.status == "ready"
    assert row.catalog_epoch != first.catalog_epoch and row.updated_at == first.updated_at
    assert row.configured_effort == "medium" and row.models == first.models
    assert events[-1]["payload"]["entry"]["revision"] == row.revision

    async def logout(*_):
        raise ProbeError("signed_out")

    monkeypatch.setitem(service._PROBES, "codex", logout)
    assert refresh(other).status == "signed_out"
    assert persistence.load(catalog_identity(get_dialect("codex"))) is None


def test_corrupt_db_and_invalid_rows_are_disposable():
    path = cache()
    path.parent.mkdir()
    path.write_bytes(b"not a database")
    identity = catalog_identity(get_dialect("codex"))
    assert persistence.load(identity) is None
    assert refresh(AgentModelCatalog()).status == "ready"
    assert persistence.load(identity).configured_model == "codex"
    assert list(path.parent.glob("*.corrupt-*"))
    with sqlite3.connect(path) as db:
        db.execute("UPDATE catalog SET metadata=?", (b"{",))
    assert persistence.load(identity) is None


@pytest.mark.parametrize("target", ["parent", "file", "wal", "directory", "disabled"])
def test_unsafe_path_never_touches_target(tmp_path, monkeypatch, target):
    path = cache()
    sentinel = tmp_path / "other"
    sentinel.mkdir()
    data = sentinel / path.name
    data.write_text("preserve")
    if target == "parent":
        path.parent.symlink_to(sentinel, target_is_directory=True)
    elif target == "disabled":
        monkeypatch.setenv("MEMCANVAS_MODEL_CACHE_PATH", "")
    elif target == "directory":
        path.mkdir(parents=True)
    else:
        path.parent.mkdir()
        (Path(str(path) + "-wal") if target == "wal" else path).symlink_to(data)
    assert refresh(AgentModelCatalog()).status == "ready"
    assert data.read_text() == "preserve"
    assert not list(sentinel.glob("*.corrupt-*"))
    if target in ("disabled", "wal"):
        assert not path.exists()


@pytest.mark.parametrize("processes", [False, True])
def test_concurrent_independent_writers_and_size_limit(processes):
    identity = catalog_identity(get_dialect("codex"))
    entry = AgentModelCatalog()._entry(get_dialect("codex"), listing=listing("public"))
    keys = [replace(identity, cache_key=sha256(bytes(i)).hexdigest()) for i in range(32)]
    executor = (
        ProcessPoolExecutor(4, mp_context=get_context("spawn"))
        if processes
        else ThreadPoolExecutor(8)
    )
    with executor as pool:
        list(pool.map(persistence.save, keys, repeat(entry)))
    assert all(persistence.load(key).configured_model == "public" for key in keys)
    entry.models[0].description = "x" * (1 << 20)
    persistence.save(identity, entry)
    assert not persistence.load(identity)


def test_input_stamp_wrapper_config_auth_env(tmp_path, monkeypatch):
    wrapper = tmp_path / "shim"
    binary = tmp_path / "actual"
    binary.write_text("first")
    wrapper.write_text(f'#!/bin/sh\nexec "{binary}" "$@"\n')
    wrapper.chmod(0o700)
    monkeypatch.setenv("MEMCANVAS_CODEX_BIN", str(wrapper))

    def stamp(agent="codex"):
        return catalog_identity(get_dialect(agent)).input_stamp

    stamps = [stamp()]
    binary.write_text("second")
    stamps.append(stamp())
    (tmp_path / "config.toml").write_text('model_catalog_json="alt.json"')
    stamps.append(stamp())
    (tmp_path / "alt.json").write_text("{}")
    stamps.append(stamp())
    (tmp_path / "auth.json").write_text("{}")
    stamps.append(stamp())
    monkeypatch.setenv("OPENAI_API_KEY", "next")
    stamps.append(stamp())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unrelated")
    assert len(set(stamps)) == len(stamps) and stamps[-1] == stamp()
    for agent, name in (
        ("claude", "settings.json"),
        ("claude", "gateway-models.json"),
        ("claude", ".credentials.json"),
        ("gemini", "oauth_creds.json"),
        ("agy", "config.json"),
        ("agy", ".gemini/antigravity-cli/settings.json"),
        ("agy", ".gemini/config/config.json"),
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        before = stamp(agent)
        (tmp_path / name).write_text("updated")
        assert stamp(agent) != before


def test_keychain_never_displays_unverified_disk_models(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    driver = get_dialect("claude")
    assert not catalog_identity(driver).verifiable
    assert refresh(AgentModelCatalog(), "claude").models
    with sqlite3.connect(cache()) as db:
        assert db.execute("SELECT verifiable FROM catalog").fetchone()[0] == 0

    async def check():
        catalog = AgentModelCatalog()
        row = (await catalog.read({}, "claude"))[0]
        assert row.status == "loading" and not row.models
        assert (await catalog.read({}, "claude", wait_ms=500))[0].source == "live"

    asyncio.run(check())
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "secret")
    assert catalog_identity(driver).verifiable


def test_generation_aba_stale_completion_cannot_pop_new_flight(monkeypatch):
    async def run():
        gates = [asyncio.Event() for _ in range(3)]
        calls, events = [], []

        async def probe(*_):
            index = len(calls)
            calls.append(index)
            await gates[index].wait()
            return listing(str(index))

        monkeypatch.setitem(service._PROBES, "codex", probe)
        catalog = AgentModelCatalog(publish=events.append)
        flights = []
        for token in ("one", "two", "one"):
            monkeypatch.setenv("OPENAI_API_KEY", token)
            row = catalog.snapshot({}, "codex")[0]
            assert not row.models
            flights.append(catalog._pending["codex"])
            await asyncio.sleep(0)
        gates[0].set()
        await flights[0]
        assert catalog._pending["codex"] is flights[2]
        gates[2].set()
        await flights[2]
        gates[1].set()
        await flights[1]
        latest = catalog.snapshot({}, "codex")[0]
        assert latest.configured_model == "2" and latest.revision > row.revision
        assert persistence.load(catalog_identity(get_dialect("codex"))).configured_model == "2"
        assert [
            e["payload"]["entry"]["configured_model"]
            for e in events
            if e["payload"]["entry"]["models"]
        ] == ["2"]

    asyncio.run(run())


def test_recheck_inputs_even_when_no_second_get(tmp_path, monkeypatch):
    async def run():
        started = []

        async def probe(*_):
            started.append(True)
            if len(started) == 1:
                (tmp_path / "config.toml").write_text('model="new"')
                return listing("old")
            return listing("new")

        monkeypatch.setitem(service._PROBES, "codex", probe)
        catalog = AgentModelCatalog()
        await catalog.refresh({}, "codex")
        final = (await catalog.read({}, "codex", wait_ms=500))[0]
        assert final.configured_model == "new"

    asyncio.run(run())


def test_total_budget_and_client_cancellation(monkeypatch):
    async def run():
        gate = asyncio.Event()
        calls = []

        async def probe(driver, command):
            calls.append(driver.id)
            await gate.wait()
            return listing(driver.id)

        for key in service._PROBES:
            monkeypatch.setitem(service._PROBES, key, probe)
        catalog = AgentModelCatalog()
        start = time.monotonic()
        result = await catalog.read({}, wait_ms=100)
        assert 0.08 <= time.monotonic() - start < 0.24
        assert len([row for row in result if row.status == "loading"]) == 3
        request = asyncio.create_task(catalog.read({}, "codex", wait_ms=1000))
        await asyncio.sleep(0)
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        gate.set()
        result = await catalog.read({}, wait_ms=1000)
        assert len([row for row in result if row.status == "ready"]) == len(calls) == 3
        assert not catalog._pending

    asyncio.run(run())


def test_prewarm_concurrency_and_override(monkeypatch):
    async def run():
        calls = []
        busy = peak = 0

        async def probe(driver, command):
            nonlocal busy, peak
            busy += 1
            peak = max(peak, busy)
            calls.append(driver.id)
            await asyncio.sleep(0.02)
            busy -= 1
            return listing(driver.id)

        for key in service._PROBES:
            monkeypatch.setitem(service._PROBES, key, probe)
        catalog = AgentModelCatalog()
        await catalog.prewarm({"codex": "blocked"}, ["codex", "gemini", "dsh", "custom"])
        assert not calls
        await catalog.prewarm({}, ["codex", "codex", "claude", "agy"])
        assert peak == 2 and sorted(calls) == ["agy", "claude", "codex"]
        await catalog.close()

    asyncio.run(run())


def test_project_workspace_transport_and_bus():
    hub = WebSocketEventHub()
    cursor = hub.current_rev
    catalog = AgentModelCatalog(publish=hub.publish_raw)
    base = refresh(catalog)
    driver = get_dialect("gemini")
    scope = dict(workspace_id="ws", project_id="A", transport="acp")
    catalog.record_live_models(driver, {"models": ["project-private"]}, **scope)
    account, event = hub.replay(cursor)
    assert account.project_id is None and account.entity_id == "codex"
    assert event.scope == "workspace" and event.entity_id == "gemini"
    assert event.event_type == "catalog.updated" and event.canvas_id is None
    assert event.project_id == "A" and event.payload["entry"]["revision"] > base.revision
    assert catalog.snapshot({}, "gemini", **scope)[0].models[0].id == "project-private"
    for key in scope:
        assert not catalog.snapshot({}, "gemini", **{**scope, key: "different"})[0].models
    assert b"project-private" not in cache().read_bytes()


def test_endpoint_query_and_ws(tmp_path):
    with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
        for query in ("wait_ms=-1", "wait_ms=4001", "agent=unknown"):
            assert client.get(CATALOG + "?" + query).status_code == 422
        with client.websocket_connect("/ws/events") as ws:
            (row,) = client.get(CATALOG + "?agent=codex&wait_ms=2500").json()
            assert row["status"] == "ready"
            event = ws.receive_json()
            assert event["event_type"] == "catalog.updated"
            assert event["payload"]["entry"] == row
            assert event["project_id"] is None


def test_self_referenced_codex_config_and_locked_db(tmp_path):
    (tmp_path / "config.toml").write_text('model_catalog_json="config.toml"')
    assert refresh(AgentModelCatalog()).status == "ready"
    with sqlite3.connect(cache()) as db:
        db.execute("BEGIN IMMEDIATE")
        assert refresh(AgentModelCatalog()).status == "ready"
        assert not list(cache().parent.glob("*.corrupt-*"))


def test_cached_refresh_and_project_overlay_survive_hydration(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-claude")
    refresh(AgentModelCatalog(), "claude")
    events = []
    catalog = AgentModelCatalog(publish=events.append)
    catalog.record_live_models(get_dialect("claude"), {"models": ["project-only"]}, project="A")
    base = catalog.snapshot({}, "claude", project="B")[0]
    assert base.source == "cached" and base.models[0].id == "claude"
    overlay = catalog.snapshot({}, "claude", project="A")[0]
    assert overlay.revision > base.revision
    assert events[-1]["project_id"] == "A"
    assert events[-1]["payload"]["entry"] == overlay.model_dump(mode="json")

    async def check():
        task = asyncio.create_task(catalog.refresh({}, "claude", project="B"))
        await asyncio.sleep(0)
        row = catalog.snapshot({}, "claude", project="B")[0]
        assert row.stale and row.source == "cached" and row.status == "loading"
        await task

    asyncio.run(check())
    assert b"project-only" not in cache().read_bytes()


def test_startup_warms_only_recent_and_explicit_preference(tmp_path, monkeypatch):
    import threading

    app = create_app(tmp_path / "ws")
    state = app.state.memcanvas
    from memcanvas_server.schemas import UpdateCodingPreferencesRequest

    state.update_coding_preferences(UpdateCodingPreferencesRequest(preferred_coding_agent="claude"))
    ws = state.workspace
    cid = ws.canvas.create_canvas("human", "fixture").id
    ws.runs.create_session("used", cid, executor="agy")
    ws.runs.create_session("unused", cid, executor="codex")
    with ws.store.transaction() as db:
        db.execute("UPDATE agent_sessions SET turn_count=1 WHERE id='used'")
    calls = []
    started = threading.Event()
    stopped = []

    async def probe(driver, command):
        calls.append(driver.id)
        if len(calls) == 2:
            started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(driver.id)

    for key in service._PROBES:
        monkeypatch.setitem(service._PROBES, key, probe)
    with TestClient(app) as client:
        assert started.wait(2)
        assert client.get("/api/health").is_success
        assert sorted(calls) == ["agy", "claude"]
    assert sorted(stopped) == ["agy", "claude"]
