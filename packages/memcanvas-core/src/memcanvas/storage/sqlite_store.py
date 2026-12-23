"""SQLite WAL storage backend with immutable snapshots, FTS5 search, and event bus."""

from .capsule_repo import CapsuleRepository
from .document_repo import DocumentRepository
from .snapshot_repo import SnapshotRepository
from .sqlite_connection import EventSubscriber as EventSubscriber
from .working_graph_repo import WorkingGraphRepository
from .workspace_repo import WorkspaceRepository


class SQLiteStore(
    WorkingGraphRepository,
    SnapshotRepository,
    CapsuleRepository,
    WorkspaceRepository,
    DocumentRepository,
):
    """Compose repositories over one connection, lock and event transaction.

    SnapshotRepository reads the working graph through GraphReadRepository so
    snapshots and live writes always share the same revision checks.
    """

    def on_proposal_decision(self, canvas_id: str, proposal_id: str, decision: str) -> None:
        """Let extensions record the decision."""
        for hook in getattr(self, "_proposal_decision_hooks", ()):
            hook(canvas_id, proposal_id, decision)
