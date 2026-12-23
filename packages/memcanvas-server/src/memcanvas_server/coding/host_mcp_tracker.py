"""Keep only acknowledged deliveries, never commands or secrets, in the workspace LRU."""

from collections import OrderedDict, defaultdict
from threading import RLock

from memcanvas_server.contracts.host_mcp import SessionMcpStatus

from .host_mcp import HostMcpResolution


class HostMcpTracker:
    def __init__(self):
        self._sessions: OrderedDict[str, tuple[str, SessionMcpStatus]] = OrderedDict()
        self._lock = RLock()

    def clear(self):
        with self._lock:
            self._sessions.clear()

    def record(self, sid: str, canvas_id: str, resolved: HostMcpResolution):
        status = SessionMcpStatus(
            session_id=sid,
            delivered=resolved.config_hashes,
            shadowed=resolved.shadowed,
            ignored=resolved.ignored_by_dialect,
            changed_since_launch={},
        )
        with self._lock:
            self._sessions[sid] = (canvas_id, status)
            self._sessions.move_to_end(sid)
            if len(self._sessions) > 2000:
                self._sessions.popitem(last=False)

    def status(self, sid):
        with self._lock:
            if sid in self._sessions:
                self._sessions.move_to_end(sid)
                return self._sessions[sid][1].model_copy(deep=True)
            return SessionMcpStatus(
                session_id=sid, delivered={}, shadowed=[], ignored=False, changed_since_launch={}
            )

    def change(self, name, action):
        affected = defaultdict(list)
        with self._lock:
            for sid, (cid, status) in self._sessions.items():
                if not status.ignored and name in status.delivered:
                    status.changed_since_launch[name] = action
                    affected[cid].append(sid)
        return affected
