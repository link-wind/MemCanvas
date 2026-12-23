"""Service-layer scope enforcement and transitive read authorization."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from memcanvas.domain.errors import PermissionDeniedError
from memcanvas.domain.models import ScopeGrant, ScopeRole
from memcanvas.storage.project_repo import current_project, ownership
from memcanvas.storage.sqlite_store import SQLiteStore

_ROLE_RANK: dict[ScopeRole, int] = {
    "read": 1,
    "write": 2,
    "admin": 3,
}


class ScopeManager:
    """Enforces read/write/admin access control strictly in the service layer."""

    def __init__(
        self,
        store: SQLiteStore,
        *,
        allow_transitive_capsule_read: bool = True,
        local_owner_id: str | None = None,
    ) -> None:
        self._store = store
        self._local_owner_id = local_owner_id
        self._caller_owner: ContextVar[str | None] = ContextVar("scope_local_owner", default=None)
        self.allow_transitive_capsule_read = allow_transitive_capsule_read

    @contextmanager
    def as_local_owner(self, actor_id: str) -> Iterator[None]:
        """Authorize a trusted local entry point for the lifetime of this call."""
        token = self._caller_owner.set(actor_id)
        try:
            yield
        finally:
            self._caller_owner.reset(token)

    def _is_local_owner(self, agent_id: str) -> bool:
        return agent_id in (self._local_owner_id, self._caller_owner.get())

    def grant(self, agent_id: str, canvas_id: str, role: ScopeRole) -> ScopeGrant:
        return self._store.grant_scope(
            ScopeGrant(agent_id=agent_id, canvas_id=canvas_id, role=role)
        )

    def has_role(self, agent_id: str, canvas_id: str, required_role: ScopeRole) -> bool:
        if (pid := current_project.get()) and ownership(self._store._conn, canvas_id) != pid:
            return False
        if self._is_local_owner(agent_id):
            return True
        actual = self._store.get_scope_role(agent_id, canvas_id)
        if actual is None:
            return False
        return _ROLE_RANK[actual] >= _ROLE_RANK[required_role]

    def require(self, agent_id: str, canvas_id: str, required_role: ScopeRole) -> None:
        if not self.has_role(agent_id, canvas_id, required_role):
            raise PermissionDeniedError(agent_id, canvas_id, required_role)

    def accessible_canvas_ids(self, agent_id: str, requested: list[str] | None = None) -> list[str]:
        granted = (
            {canvas.id for canvas in self._store.list_canvases()}
            if self._is_local_owner(agent_id)
            else set(self._store.list_accessible_canvas_ids(agent_id))
        )
        if requested is None:
            return sorted(granted)
        return [cid for cid in requested if cid in granted]

    def require_capsule_read(
        self,
        agent_id: str,
        capsule_id: str,
        *,
        via_canvas_id: str | None = None,
    ) -> None:
        """Authorize read-only expansion of a capsule.

        Allowed if the agent has direct ``read`` access to the capsule's source canvas,
        OR (when transitive read is enabled) has ``read`` access to ``via_canvas_id`` and
        the capsule is reachable from ``via_canvas_id`` via imported capsules.
        """
        capsule = self._store.get_capsule(capsule_id)
        if self.has_role(agent_id, capsule.source_canvas_id, "read"):
            return

        if self.allow_transitive_capsule_read:
            if (
                via_canvas_id is not None
                and self.has_role(agent_id, via_canvas_id, "read")
                and self._is_capsule_reachable_from_canvas(via_canvas_id, capsule_id)
            ):
                return
            # Also check transitive reachability from any directly authorized canvas
            # (handles multi-hop drill-down when via_canvas_id is omitted or names an
            # intermediate snapshot canvas rather than the root composition canvas).
            for granted_canvas_id in self.accessible_canvas_ids(agent_id):
                if granted_canvas_id == via_canvas_id:
                    continue
                if self._is_capsule_reachable_from_canvas(granted_canvas_id, capsule_id):
                    return

        raise PermissionDeniedError(agent_id, capsule.source_canvas_id, "read")

    def _is_capsule_reachable_from_canvas(self, canvas_id: str, target_capsule_id: str) -> bool:
        queue: deque[str] = deque()
        visited_capsules: set[str] = set()

        for imp in self._store.list_canvas_imports(canvas_id):
            if imp.capsule_id == target_capsule_id:
                return True
            if imp.capsule_id not in visited_capsules:
                visited_capsules.add(imp.capsule_id)
                queue.append(imp.capsule_id)

        while queue:
            cid = queue.popleft()
            cap = self._store.get_capsule(cid)
            snap = self._store.get_snapshot(cap.source_canvas_id, cap.source_version)
            for node in snap.nodes:
                if node.kind != "capsule":
                    continue
                nested_id = node.metadata.get("capsule_id")
                if not isinstance(nested_id, str):
                    continue
                if nested_id == target_capsule_id:
                    return True
                if nested_id not in visited_capsules:
                    visited_capsules.add(nested_id)
                    queue.append(nested_id)
        return False
