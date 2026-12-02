"""Unified AgentRuntime running identical tool-calling loops across all MemoryBackends."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.cost import CostSummary, CostTracker
from memcanvas.runtime.llm import ChatMessage, LLMProvider
from memcanvas.runtime.protocol import MemoryBackend, TaskState, ToolResult, ToolSpec

_MAINTENANCE_TOOLS = frozenset(
    {"upsert_node", "link_nodes", "pack_canvas", "import_capsule", "write_file", "summarize_dir"}
)
_EXPAND_TOOLS = frozenset({"inspect", "read_file"})
_SEARCH_TOOLS = frozenset({"search_memory", "search_files"})


class StepTrace(BaseModel):
    step: int
    compiled_tokens: int
    expansion_hint_count: int
    omitted_ref_count: int
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    assistant_content: str = ""


class AgentRunResult(BaseModel):
    task_id: str
    backend_name: str
    agent_id: str
    final_answer: str
    parsed_json: dict[str, Any] | None = None
    steps_taken: int
    terminated_reason: str
    cost: CostSummary
    traces: list[StepTrace] = Field(default_factory=list)


_DEFAULT_SYSTEM_PROMPT = (
    "You are a rigorous scientific research assistant working in a structured memory workspace.\n"
    "Follow these strict rules:\n"
    "1. Ground every technical decision and claim in explicit citations from workspace memory.\n"
    "2. Check for caveats, limitations, contradictions, and superseded findings before deciding.\n"
    "3. If expansion hints or summaries indicate hidden constraints, inspect underlying evidence.\n"
    "4. Return your final answer strictly as a valid JSON object matching the task schema."
)


class AgentRuntime:
    """Executes an identical budgeted ReAct/tool-calling loop over any MemoryBackend."""

    def __init__(
        self,
        backend: MemoryBackend,
        provider: LLMProvider,
        *,
        system_prompt: str = _DEFAULT_SYSTEM_PROMPT,
        input_cost_per_1m: float = 0.0,
        output_cost_per_1m: float = 0.0,
        cache_read_cost_per_1m: float = 0.0,
    ) -> None:
        self.backend = backend
        self.provider = provider
        self.system_prompt = system_prompt
        self.input_cost_per_1m = input_cost_per_1m
        self.output_cost_per_1m = output_cost_per_1m
        self.cache_read_cost_per_1m = cache_read_cost_per_1m

    def run_task(
        self,
        *,
        agent_id: str,
        task_state: TaskState,
        task_prompt: str,
        working_budget: int = 1600,
        max_steps: int = 10,
        max_total_tokens: int = 30000,
    ) -> AgentRunResult:
        tracker = CostTracker(
            input_cost_per_1m=self.input_cost_per_1m,
            output_cost_per_1m=self.output_cost_per_1m,
            cache_read_cost_per_1m=self.cache_read_cost_per_1m,
        )
        tools: list[ToolSpec] = self.backend.get_tool_specs(agent_id)
        history: list[ChatMessage] = [ChatMessage(role="user", content=task_prompt)]
        traces: list[StepTrace] = []
        final_answer = ""
        terminated_reason = "max_steps"
        expanded_capsule_ids: list[str] = list(task_state.expanded_capsule_ids)

        for step in range(1, max_steps + 1):
            cur_state = task_state.model_copy(
                update={"step": step, "expanded_capsule_ids": list(expanded_capsule_ids)}
            )
            compiled = self.backend.compile_working_context(agent_id, cur_state, working_budget)
            tracker.record_context_compile(compiled.estimated_tokens)

            messages = [
                ChatMessage(role="system", content=self.system_prompt),
                ChatMessage(
                    role="system",
                    content=(
                        f"## Current Working Memory (budget={compiled.token_budget})\n"
                        f"{compiled.text}"
                    ),
                ),
                *history,
            ]
            response = self.provider.generate(messages, tools)
            tracker.record_llm_call(
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                cache_hit_tokens=response.cache_hit_tokens,
                reasoning_tokens=response.reasoning_tokens,
                latency_ms=response.latency_ms,
            )

            step_trace = StepTrace(
                step=step,
                compiled_tokens=compiled.estimated_tokens,
                expansion_hint_count=len(compiled.expansion_hints),
                omitted_ref_count=len(compiled.omitted_refs),
                assistant_content=response.content,
            )

            if not response.tool_calls:
                final_answer = response.content.strip()
                terminated_reason = "completed"
                traces.append(step_trace)
                break

            history.append(
                ChatMessage(
                    role="assistant",
                    content=response.content,
                    reasoning_content=response.reasoning_content,
                    tool_calls=response.tool_calls,
                )
            )

            for call in response.tool_calls:
                res: ToolResult = self.backend.execute_tool(agent_id, call.name, call.arguments)
                serialized = res.model_dump_json()
                out_tokens = res.token_cost or estimate_tokens(serialized)
                is_expand = call.name in _EXPAND_TOOLS and (
                    "capsule_id" in call.arguments
                    or call.name == "read_file"
                    or bool(res.data.get("expanded_capsule_id"))
                )
                if res.ok:
                    exp_cid = res.data.get("expanded_capsule_id")
                    if isinstance(exp_cid, str) and exp_cid not in expanded_capsule_ids:
                        expanded_capsule_ids.append(exp_cid)
                tracker.record_tool_call(
                    call.name,
                    output_tokens=out_tokens,
                    is_maintenance=call.name in _MAINTENANCE_TOOLS,
                    is_expand=is_expand,
                    is_search=call.name in _SEARCH_TOOLS,
                )
                step_trace.tool_calls.append(
                    {
                        "name": call.name,
                        "args": call.arguments,
                        "ok": res.ok,
                        "token_cost": out_tokens,
                    }
                )
                history.append(
                    ChatMessage(
                        role="tool",
                        tool_call_id=call.id,
                        name=call.name,
                        content=serialized,
                    )
                )

            traces.append(step_trace)
            if tracker.summary.total_llm_tokens >= max_total_tokens:
                terminated_reason = "token_budget_exceeded"
                final_answer = response.content.strip()
                break

        # If tool turns exhausted before a final text answer, grant one tool-free synthesis turn.
        if terminated_reason != "completed" and _extract_json_object(final_answer) is None:
            cur_state = task_state.model_copy(
                update={
                    "step": len(traces) + 1,
                    "expanded_capsule_ids": list(expanded_capsule_ids),
                }
            )
            compiled = self.backend.compile_working_context(agent_id, cur_state, working_budget)
            tracker.record_context_compile(compiled.estimated_tokens)
            final_messages = [
                ChatMessage(role="system", content=self.system_prompt),
                ChatMessage(
                    role="system",
                    content=(
                        f"## Current Working Memory (budget={compiled.token_budget})\n"
                        f"{compiled.text}"
                    ),
                ),
                *history,
                ChatMessage(
                    role="user",
                    content=(
                        "Tool budget exhausted. Do NOT request more tools. "
                        "Synthesize and return ONLY the final valid JSON answer now "
                        "using all evidence already gathered."
                    ),
                ),
            ]
            resp_final = self.provider.generate(final_messages, [])
            tracker.record_llm_call(
                prompt_tokens=resp_final.prompt_tokens,
                completion_tokens=resp_final.completion_tokens,
                cache_hit_tokens=resp_final.cache_hit_tokens,
                reasoning_tokens=resp_final.reasoning_tokens,
                latency_ms=resp_final.latency_ms,
            )
            if resp_final.content.strip():
                final_answer = resp_final.content.strip()
            traces.append(
                StepTrace(
                    step=len(traces) + 1,
                    compiled_tokens=compiled.estimated_tokens,
                    expansion_hint_count=len(compiled.expansion_hints),
                    omitted_ref_count=len(compiled.omitted_refs),
                    assistant_content=final_answer,
                )
            )

        parsed = _extract_json_object(final_answer)
        return AgentRunResult(
            task_id=task_state.task_id,
            backend_name=self.backend.name,
            agent_id=agent_id,
            final_answer=final_answer,
            parsed_json=parsed,
            steps_taken=len(traces),
            terminated_reason=terminated_reason,
            cost=tracker.summary,
            traces=traces,
        )


def _extract_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3:
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(stripped[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
        return None
