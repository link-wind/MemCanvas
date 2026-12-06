"""Unified MemoryBackend protocol for fair evaluation across baselines and ablations."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, Field

from memcanvas.domain.models import CompiledContext


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters_schema: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] | None = None
    token_cost: int = 0
    trace_id: str | None = None


class TaskState(BaseModel):
    task_id: str
    canvas_id: str
    query: str
    step: int = 0
    focused_node_id: str | None = None
    expanded_capsule_ids: list[str] = Field(default_factory=list)
    unexpanded_nested_capsule_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryBackend(Protocol):
    """Contract shared by MemCanvas, ModularGraph, FlatGraph, and Filesystem baselines."""

    name: str

    def compile_working_context(
        self,
        agent_id: str,
        task_state: TaskState,
        budget: int,
    ) -> CompiledContext: ...

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]: ...

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolResult: ...
