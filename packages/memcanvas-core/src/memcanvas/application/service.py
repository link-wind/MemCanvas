"""Unified WorkspaceApplicationService shared across FastAPI, MCP, and CLI surfaces."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from memcanvas.compiler.context_compiler import CompilerConfig
from memcanvas.domain.models import (
    Capsule,
    CapsuleContract,
    CompiledContext,
    CompositionFinding,
    MemoryMaintenanceReport,
    MemoryProposal,
    Node,
)
from memcanvas.engine.composition_validator import SemanticReviewCallable

if TYPE_CHECKING:
    from memcanvas.engine.embeddings import TextEmbedder
    from memcanvas.runtime.gateway import ProviderGateway
    from memcanvas.workspace import MemCanvasWorkspace


class WorkspaceApplicationService:
    """Cohesive domain orchestration facade guaranteeing REST/MCP parity."""

    def __init__(self, workspace: MemCanvasWorkspace) -> None:
        self._ws = workspace

    def compile_context(
        self,
        actor_id: str,
        *,
        canvas_id: str | None = None,
        query: str = "",
        token_budget: int = 1200,
        max_canvases: int = 2,
        config: CompilerConfig | None = None,
        focused_node_ids: Sequence[str] = (),
        pinned_node_ids: Sequence[str] = (),
        include_proposed: bool = False,
        use_cache: bool = True,
        embedder: TextEmbedder | None = None,
        run_id: str | None = None,
    ) -> CompiledContext:
        """Compile a specific Canvas or route across accessible workspace Canvases."""
        if canvas_id:
            return self._ws.compiler.compile(
                actor_id,
                canvas_id,
                query=query,
                token_budget=token_budget,
                config=config,
                run_id=run_id,
                focused_node_ids=focused_node_ids,
                pinned_node_ids=pinned_node_ids,
                embedder=embedder,
                include_proposed=include_proposed,
                use_cache=use_cache,
            )
        return self._ws.compiler.route_and_compile(
            actor_id,
            query,
            token_budget=token_budget,
            max_canvases=max_canvases,
            config=config,
            run_id=run_id,
            embedder=embedder,
            include_proposed=include_proposed,
        )

    def pack_capsule(
        self,
        actor_id: str,
        canvas_id: str,
        contract: CapsuleContract,
        *,
        expected_rev: int,
        commit_msg: str = "pack_canvas",
        enable_lint: bool = True,
        enable_detail_index: bool = True,
        capsule_id: str | None = None,
        run_id: str | None = None,
    ) -> tuple[Capsule, int]:
        return self._ws.composition.pack_canvas(
            actor_id,
            canvas_id,
            contract,
            expected_rev=expected_rev,
            commit_msg=commit_msg,
            enable_lint=enable_lint,
            enable_detail_index=enable_detail_index,
            capsule_id=capsule_id,
            run_id=run_id,
        )

    def import_capsule(
        self,
        actor_id: str,
        target_canvas_id: str,
        capsule_id: str,
        *,
        expected_rev: int,
        node_id: str | None = None,
        run_id: str | None = None,
    ) -> tuple[Node, int, list[CompositionFinding]]:
        return self._ws.composition.import_capsule_with_diagnostics(
            actor_id,
            target_canvas_id,
            capsule_id,
            expected_rev=expected_rev,
            node_id=node_id,
            run_id=run_id,
        )

    def validate_composition(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        enable_semantic_review: bool = False,
        gateway: ProviderGateway | None = None,
        model: str = "deepseek-v3.2",
        provider_name: str | None = None,
        timeout_seconds: float = 15.0,
        semantic_reviewer: SemanticReviewCallable | None = None,
    ) -> list[CompositionFinding]:
        return self._ws.composition.validate_composition(
            actor_id,
            canvas_id,
            enable_semantic_review=enable_semantic_review,
            gateway=gateway,
            model=model,
            provider_name=provider_name,
            timeout_seconds=timeout_seconds,
            semantic_reviewer=semantic_reviewer,
        )

    def propose_memory(
        self,
        actor_id: str,
        canvas_id: str,
        items: list[dict[str, Any]],
        *,
        expected_rev: int | None = None,
        embedder: TextEmbedder | None = None,
        run_id: str | None = None,
    ) -> MemoryProposal:
        return self._ws.consolidation.propose_memory(
            actor_id,
            canvas_id,
            items,
            expected_rev=expected_rev,
            embedder=embedder,
            run_id=run_id,
        )

    def list_proposals(self, actor_id: str, canvas_id: str) -> list[MemoryProposal]:
        return self._ws.consolidation.list_proposals(actor_id, canvas_id)

    def review_proposal(
        self,
        actor_id: str,
        canvas_id: str,
        proposal_id: str,
        *,
        decision: Literal["accept", "reject"],
        expected_rev: int,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        return self._ws.consolidation.review_proposal(
            actor_id,
            canvas_id,
            proposal_id,
            decision=decision,
            expected_rev=expected_rev,
            run_id=run_id,
        )

    def maintenance_report(
        self,
        actor_id: str,
        canvas_id: str,
        *,
        base_dir: Path | None = None,
        allowed_code_roots: list[Path] | None = None,
    ) -> MemoryMaintenanceReport:
        return self._ws.consolidation.analyze_maintenance(
            actor_id,
            canvas_id,
            base_dir=base_dir,
            allowed_code_roots=allowed_code_roots,
        )
