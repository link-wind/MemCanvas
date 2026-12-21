"""Full-stuffing baseline with an explicit usable model context limit."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from memcanvas.domain.models import CompiledContext, DocChunk
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime.protocol import TaskState, ToolResult, ToolSpec


class LongContextBackend:
    name = "long_context"

    def __init__(self, chunks: Iterable[DocChunk], *, max_context_tokens: int) -> None:
        corpus = tuple(chunks)
        self._refs = [chunk.source_ref for chunk in corpus]
        self._text = "\n\n".join(f"[{chunk.source_ref}]\n{chunk.text}" for chunk in corpus)
        self._tokens = estimate_tokens(self._text)
        self.max_context_tokens = max_context_tokens
        if self._tokens > max_context_tokens:
            raise ValueError(
                f"Full corpus requires approximately {self._tokens} tokens, over the usable "
                f"full-stuffing limit of {max_context_tokens}."
            )

    def compile_working_context(
        self, agent_id: str, task_state: TaskState, budget: int
    ) -> CompiledContext:
        return CompiledContext(
            canvas_id=task_state.canvas_id,
            token_budget=self.max_context_tokens,
            estimated_tokens=self._tokens,
            text=self._text,
            included_refs=self._refs,
        )

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        return []

    def execute_tool(self, agent_id: str, tool_name: str, args: dict[str, Any]) -> ToolResult:
        return ToolResult(ok=False, error={"message": "Full-stuffing exposes no tools."})
