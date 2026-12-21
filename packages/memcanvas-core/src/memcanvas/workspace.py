"""High-level facade wiring Store, ScopeManager, Canvas, Composition, and Compiler."""

from __future__ import annotations

from pathlib import Path

from memcanvas.application.service import WorkspaceApplicationService
from memcanvas.compiler.context_compiler import CompilerConfig, ContextCompiler
from memcanvas.engine.canvas_engine import CanvasEngine
from memcanvas.engine.composition import CompositionEngine
from memcanvas.engine.consolidation import ConsolidationEngine
from memcanvas.engine.scope import ScopeManager
from memcanvas.storage.coordination_repo import CoordinationRepository
from memcanvas.storage.run_repo import RunRepository
from memcanvas.storage.sqlite_store import SQLiteStore


class MemCanvasWorkspace:
    """Entry point for opening or creating a local MemCanvas SQLite workspace."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        compiler_config: CompilerConfig | None = None,
        allow_transitive_capsule_read: bool = True,
        local_owner_id: str | None = None,
    ) -> None:
        self.store = SQLiteStore(db_path)
        self.runs = RunRepository(self.store)
        self.coordination = CoordinationRepository(self.store)
        self.scope = ScopeManager(
            self.store,
            allow_transitive_capsule_read=allow_transitive_capsule_read,
            local_owner_id=local_owner_id,
        )
        self.canvas = CanvasEngine(self.store, self.scope)
        self.composition = CompositionEngine(self.store, self.scope)
        self.consolidation = ConsolidationEngine(self.store, self.scope)
        self.compiler = ContextCompiler(self.store, self.scope, config=compiler_config)
        self.service = WorkspaceApplicationService(self)

    def close(self) -> None:
        self.store.close()

    def __enter__(self) -> MemCanvasWorkspace:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
