"""MemCanvasBackend (full + configurable ablations) and ModularGraphBackend baseline."""

from __future__ import annotations

from dataclasses import dataclass

from memcanvas.compiler.context_compiler import CompilerConfig
from memcanvas.domain.models import CompiledContext
from memcanvas_eval.runtime.protocol import TaskState
from memcanvas.workspace import MemCanvasWorkspace

from .canvas_actions import CanvasActions
from .canvas_specs import CanvasToolSpecs


@dataclass(frozen=True)
class AblationPolicy:
    """Feature flags enabling strict controlled ablations on the same underlying engine."""

    enable_edges: bool = True
    enable_contracts: bool = True
    enable_lint: bool = True
    enable_detail_index: bool = True
    enable_expansion_hints: bool = True
    conflict_aware_expand: bool = True
    enable_lazy_expand: bool = True
    enable_session_aware_hint_suppression: bool = True


MemCanvasPolicy = AblationPolicy


class MemCanvasBackend(CanvasActions, CanvasToolSpecs):
    """Full MemCanvas MemoryBackend exposing 6 core composable canvas tools."""

    def __init__(
        self,
        workspace: MemCanvasWorkspace,
        *,
        name: str = "memcanvas",
        policy: AblationPolicy | None = None,
        enable_contracts: bool | None = None,
    ) -> None:
        self.workspace = workspace
        self.name = name
        base_policy = policy or AblationPolicy()
        if enable_contracts is not None:
            base_policy = AblationPolicy(
                enable_edges=base_policy.enable_edges,
                enable_contracts=enable_contracts,
                enable_lint=base_policy.enable_lint and enable_contracts,
                enable_detail_index=base_policy.enable_detail_index,
                enable_expansion_hints=base_policy.enable_expansion_hints and enable_contracts,
                conflict_aware_expand=base_policy.conflict_aware_expand and enable_contracts,
                enable_lazy_expand=base_policy.enable_lazy_expand,
                enable_session_aware_hint_suppression=(
                    base_policy.enable_session_aware_hint_suppression
                ),
            )
        self.policy = base_policy
        self._compiler_cfg = CompilerConfig(
            enable_edges=self.policy.enable_edges,
            enable_expansion_hints=self.policy.enable_expansion_hints,
            enable_composition_conflicts=self.policy.enable_contracts,
        )

    def compile_working_context(
        self,
        agent_id: str,
        task_state: TaskState,
        budget: int,
    ) -> CompiledContext:
        return self.workspace.compiler.compile(
            agent_id,
            task_state.canvas_id,
            query=task_state.query,
            token_budget=budget,
            config=self._compiler_cfg,
            run_id=task_state.task_id,
            exclude_capsule_ids=(
                set(task_state.expanded_capsule_ids)
                if self.policy.enable_session_aware_hint_suppression
                else None
            ),
            frontier_capsule_ids=(
                task_state.unexpanded_nested_capsule_ids
                if self.policy.enable_session_aware_hint_suppression
                else ()
            ),
            focused_node_ids=([task_state.focused_node_id] if task_state.focused_node_id else ()),
        )


class ModularGraphBackend(MemCanvasBackend):
    """Controlled strong baseline: subgraph snapshots & summaries without contracts/lint/hints."""

    def __init__(self, workspace: MemCanvasWorkspace) -> None:
        super().__init__(
            workspace,
            name="modular_graph",
            policy=MemCanvasPolicy(
                enable_edges=True,
                enable_contracts=False,
                enable_lint=False,
                enable_detail_index=False,
                enable_expansion_hints=False,
                conflict_aware_expand=False,
                enable_lazy_expand=True,
            ),
        )
