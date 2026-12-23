"""Loop-local account listings and separate project-scoped session observations."""

import asyncio
import secrets
import time
from collections import Counter
from datetime import UTC, datetime

from memcanvas.domain.errors import InvalidReferenceError

from ..driver import AgentDriver, get_dialect, list_dialects
from ..instances import Registry
from . import persistence
from .identity import catalog_identity, private_values
from .models import AgentModelCatalogEntry, parse_models
from .probes import process
from .probes.antigravity import discover_agy
from .probes.claude import discover_claude
from .probes.codex import discover_codex
from .probes.process import Listing, ProbeError

_PROBES = {"codex": discover_codex, "claude": discover_claude, "agy": discover_agy}


def _command(driver):
    try:
        return driver.executable()
    except (InvalidReferenceError, OSError):
        return []


class AgentModelCatalog:
    def __init__(self, ttl: float = 300, *, publish=None):
        self.ttl = ttl
        self.publish = publish
        self.epoch = secrets.randbits(52)
        self.revision = 0
        self._generation = Counter()
        self._identities = {}
        self._cache = {}
        self._observed = {}
        self._pending = {}
        self._tasks = set()
        self._writes = asyncio.Lock()

    def _entry(self, driver, available=True, *, listing=None, error=None, status=None):
        listing = listing or Listing([])
        return AgentModelCatalogEntry(
            agent_id=driver.id,
            provider_instance_id=driver.provider_instance_id,
            available=available,
            status=status or ("ready" if listing.models else "unavailable"),
            source="live" if listing.models else "unavailable",
            catalog_epoch=self.epoch,
            revision=0,
            configured_model=listing.configured_model,
            configured_effort=listing.configured_effort,
            models=listing.models,
            supports_custom_model=driver.supports_model_override
            or driver.acp_supports_model_override,
            updated_at=datetime.now(UTC).isoformat(),
            error=error,
        )

    def _commit(self, entry, *, observation=None, ttl=None, notify=True):
        self.revision += 1
        entry = entry.model_copy(update={"revision": self.revision})
        expires = time.monotonic() + (self.ttl if ttl is None else ttl)
        if observation:
            self._observed[observation] = expires, entry
        else:
            self._cache[entry.provider_instance_id] = expires, entry
        if self.publish and notify:
            self.publish(
                {
                    "event_type": "catalog.updated",
                    "scope": "workspace",
                    "entity_id": entry.provider_instance_id,
                    "project_id": observation[1] if observation else None,
                    "canvas_id": None,
                    "payload": {"entry": entry.model_dump(mode="json")},
                }
            )
        if observation is None and notify:
            # A newer base revision (including hydration in a different project)
            # must not hide this project's still-live observation on WS clients.
            for scope, (until, row) in sorted(
                self._observed.items(), key=lambda item: item[1][1].revision
            ):
                if scope[2] != entry.provider_instance_id:
                    continue
                if entry.status == "signed_out":
                    del self._observed[scope]
                elif (remaining := until - time.monotonic()) > 0:
                    self._commit(row, observation=scope, ttl=remaining)
        return entry

    def forget_instance(self, key, *, cancel=True):
        self._generation[key] += 1
        self._identities.pop(key, None)
        if (task := self._pending.pop(key, None)) and cancel:
            task.cancel()
        self._cache.pop(key, None)
        for scope in list(self._observed):
            if scope[2] == key:
                del self._observed[scope]

    def _identify(self, driver, command):
        key = driver.provider_instance_id
        identity = catalog_identity(driver, command)
        if self._identities.get(key) != identity:
            # Late probes can finish, but their generation must never be committed.
            self.forget_instance(key, cancel=False)
            self._identities[key] = identity
        return identity

    def record_live_models(
        self,
        driver: AgentDriver,
        frame: dict,
        *,
        project=None,
        project_id=None,
        workspace_id=None,
        transport=None,
        identity=None,
    ):
        pid = project_id or project
        if (
            not pid
            or driver.cli_override is not None
            or driver.id not in ("gemini", "agy", "claude")
        ):
            return
        try:
            models = parse_models(frame, driver.id)
        except (ValueError, RecursionError):
            return
        if models:
            current = self._identify(driver, _command(driver))
            if identity and current != identity:
                return
            scope = (workspace_id, pid, driver.provider_instance_id, current.cache_key, transport)
            self._commit(self._entry(driver, listing=Listing(models)), observation=scope)

    async def _discover(self, driver, command):
        try:
            timeout = process.PROBE_TIMEOUT * (2.5 if driver.id == "agy" else 1.0)
            async with asyncio.timeout(timeout):
                listing = await _PROBES[driver.id](driver, command)
            return self._entry(driver, listing=listing, error=None if listing.models else "empty")
        except ProbeError as exc:
            reason = str(exc)
            status = {
                "signed_out": "signed_out",
                "offline": "unavailable",
                "unsupported": "unavailable",
            }.get(reason, "error")
            return self._entry(driver, status=status, error=reason)
        except TimeoutError:
            return self._entry(driver, status="error", error="timeout")
        except Exception:
            return self._entry(driver, status="error", error="probe_failed")

    async def _probe(self, driver, command, identity, generation):
        key = driver.provider_instance_id
        try:
            if generation != self._generation[key]:
                return
            result = await self._discover(driver, command)
            if generation != self._generation[key]:
                return
            current = _command(driver)
            if catalog_identity(driver, current) != identity:
                self._get(driver)
                return
            entry = self._commit(result)
            async with self._writes:
                if generation == self._generation[key]:
                    write = asyncio.create_task(
                        asyncio.to_thread(persistence.save, identity, entry, private_values(driver))
                    )
                    try:
                        await asyncio.shield(write)
                    except asyncio.CancelledError:
                        # A worker thread cannot be cancelled midway through a transaction.
                        await write
                        raise
        finally:
            if self._pending.get(key) is asyncio.current_task():
                del self._pending[key]

    def _hydrate(self, driver, identity):
        metadata = persistence.load(identity)
        if not metadata:
            return
        age = (datetime.now(UTC) - datetime.fromisoformat(metadata.updated_at)).total_seconds()
        if age < 0:
            return
        entry = self._entry(driver, listing=metadata)
        entry.updated_at = metadata.updated_at
        entry.source = "cached"
        if age >= self.ttl:
            entry.stale = True
            entry.status = "loading"
        self._commit(entry, ttl=max(0, self.ttl - age))

    def _get(self, driver, force=False, *, workspace_id=None, project_id=None, transport=None):
        key = driver.provider_instance_id
        command = _command(driver)
        if driver.cli_override is not None or (driver.id not in _PROBES and driver.id != "gemini"):
            error = "override_blocked" if driver.cli_override is not None else "unsupported"
            self.revision += 1
            entry = self._entry(driver, bool(command), error=error)
            entry.revision = self.revision
            return entry, None
        identity = self._identify(driver, command)
        now = time.monotonic()
        expired = False
        matches = []
        for scope, (until, entry) in list(self._observed.items()):
            if scope[:4] != (workspace_id, project_id, key, identity.cache_key):
                continue
            if transport and scope[4] != transport:
                continue
            if until <= now:
                del self._observed[scope]
                expired = True
            else:
                matches.append(entry)
        if matches:
            return max(matches, key=lambda row: row.revision), None
        if key not in self._cache and command and driver.id in _PROBES and not force:
            self._hydrate(driver, identity)
        expires, cached = self._cache.get(key, (0, None))
        if key in self._pending or (not force and expires > time.monotonic()):
            if expired:
                cached = self._commit(cached, ttl=expires - now)
            return cached, self._pending.get(key)
        if not command or driver.id == "gemini":
            reason = "session_required" if command else "not_installed"
            entry = self._entry(driver, bool(command), error=reason)
            return self._commit(entry, notify=expired or self._generation[key] > 1), None
        entry = self._entry(driver, status="loading")
        if cached and cached.models and identity.verifiable:
            entry = cached.model_copy(
                update={"source": "cached", "stale": True, "status": "loading"}
            )
        entry = self._commit(entry, notify=expired or bool(cached) or self._generation[key] > 1)
        task = asyncio.create_task(self._probe(driver, command, identity, self._generation[key]))
        self._pending[key] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return entry, task

    def _rows(
        self,
        overrides,
        agent,
        force,
        project=None,
        provider_instance_id=None,
        registry=None,
        **scope,
    ):
        if provider_instance_id:
            agent = agent or provider_instance_id.partition(":")[0]
        registry = registry or Registry()
        if project is not None:
            scope["project_id"] = project
        return [
            self._get(
                registry.bind(get_dialect(key, overrides), provider_instance_id), force, **scope
            )
            for key in ([agent] if agent else list_dialects())
        ]

    def snapshot(self, overrides, agent=None, **scope) -> list[AgentModelCatalogEntry]:
        return [entry for entry, _ in self._rows(overrides, agent, False, **scope)]

    async def read(self, overrides, agent=None, *, wait_ms=0, force=False, **scope):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + min(wait_ms, 4000) / 1000
        rows = self._rows(overrides, agent, force, **scope)
        tasks = [task for _, task in rows if task]
        if not tasks or not (wait_ms or force):
            return [entry for entry, _ in rows]
        pending = asyncio.gather(*(asyncio.shield(task) for task in tasks))
        if force:
            await pending
        else:
            try:
                await asyncio.wait_for(pending, max(0, deadline - loop.time()))
            except TimeoutError:
                pass
        return self.snapshot(overrides, agent, **scope)

    async def refresh(self, overrides, agent=None, **scope):
        return await self.read(overrides, agent, force=True, **scope)

    async def prewarm(self, overrides, agents):
        epoch = self.epoch
        limit = asyncio.Semaphore(2)

        async def warm(key):
            async with limit:
                driver = get_dialect(key)
                if epoch == self.epoch and _command(driver):
                    _, task = self._get(driver)
                    if task:
                        await asyncio.shield(task)

        await asyncio.gather(
            *(warm(k) for k in dict.fromkeys(agents) if k in _PROBES and k not in overrides)
        )

    async def close(self):
        self.epoch = secrets.randbits(52)
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._pending.clear()
        self._cache.clear()
        self._observed.clear()
        self._identities.clear()
