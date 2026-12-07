"""Async streaming AgentRuntime with concurrent tool scheduling, cancellation, and HITL."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.agent_runtime import (
    _DEFAULT_SYSTEM_PROMPT,
    _EXPAND_TOOLS,
    _MAINTENANCE_TOOLS,
    _SEARCH_TOOLS,
    AgentRunResult,
    StepTrace,
    _extract_json_object,
)
from memcanvas.runtime.cost import CostTracker
from memcanvas.runtime.llm import (
    ChatMessage,
    ImageAttachmentInput,
    LLMProvider,
    LLMResponse,
    StreamChunk,
    ToolCall,
)
from memcanvas.runtime.protocol import MemoryBackend, TaskState, ToolResult, ToolSpec

INTERACTIVE_SYSTEM_PROMPT = (
    "You are MemCanvas Copilot, an autonomous progressive project, architecture, and research "
    "memory agent.\n"
    "Adapt your tool use naturally to the user's intent across software engineering, scientific "
    "research, or hybrid projects:\n"
    "1. Ground conclusions and designs in explicit node citations ([node_id]), source_ref, or "
    "mounted attachments (UI mockups, figures, code_ref files, open-source repos, papers).\n"
    "2. Inspect caveats, contradictions, stale code drift warnings, and capsule expansion hints "
    "before recommending or modifying downstream work. When a local code repository is bound, "
    "use `list_repo_files`, `read_repo_file`, and `search_repo_code` to inspect real README, "
    "docs, manifests, and module source files instead of guessing from filenames alone.\n"
    "3. When planning, designing, or progressively constructing a project on the canvas: first "
    "inspect `get_canvas_overview`, gather external references sparingly with short 2-4 keyword "
    "queries (1-3 targeted `search_github` calls max, never long sentences or "
    "bulk polling), then persist structured "
    "nodes (`module`, `artifact`, `reference`, `decision`, `evidence`) with `progress` "
    "(`planned`, `building`, `verified`, `blocked`) and multimodal `attachments` (UI/diagram "
    "images or HTML via `attach_artifact`, local `code_ref` files with line ranges, or `repo` "
    "links), connected by semantic edges (`depends_on`, `implements`, `references`, `supports`, "
    "`qualifies`, `contradicts`, `supersedes`) atomically via `mutate_graph` (keep `depends_on` / "
    "`implements` / `supersedes` strictly acyclic without self-loops or duplicate edges: "
    "caller/overview --depends_on--> lower subsystem/dependency (top-down architectural layering: "
    "overview -> entry/UI/API -> core/agent/engine -> storage/clients/infra), "
    "artifact/prototype --implements--> module, decision --qualifies/references--> module; "
    "NEVER draw overview --implements--> subsystem or connect `module`/`capsule`/`artifact` to "
    "`evidence`/`reference` with `depends_on` or `implements` — use `references` toward "
    "`reference` nodes and `evidence --supports/qualifies--> target` instead, and leave no "
    "isolated nodes or stale `[node_id]` citations).\n"
    "4. Hierarchical Sub-Canvases & Capsule Packing (IMPORTANT for multi-module architectures): "
    "keep abstraction depth uniform across sibling nodes — do NOT expand one module into a deep "
    "sub-canvas while leaving peer subsystems with 5+ distinct sub-components stuffed inside a "
    "single giant card, and do NOT flatten logically nested subsystems onto the root canvas:\n"
    "   a) Call `create_canvas(title=..., description=...)` to create a dedicated sub-canvas;\n"
    "   b) Populate the sub-canvas via `mutate_graph(canvas_id=sub_canvas_id, ...)`;\n"
    "   c) Run `lint_canvas(canvas_id=sub_canvas_id)` first, then call `pack_canvas(...)` to "
    "freeze a versioned Capsule;\n"
    "   d) Call `import_capsule(target_canvas_id=parent_canvas_id, capsule_id=...)` to mount it "
    "onto its true logical parent canvas (e.g., if subsystem B belongs inside subsystem A, import "
    "B's Capsule directly into A's sub-canvas rather than adding a text-only reference, then "
    "re-pack A) and link it to sibling modules via `mutate_graph`.\n"
    "   e) If an existing flat canvas grows dense (>= 8-9 non-capsule nodes) or you see "
    "`[COMPACT SUGGESTED]`, proactively call `compact_subcanvas(source_canvas_id=..., "
    "node_ids=[...], subcanvas_title=...)` to fold cohesive clusters into sub-canvas Capsules "
    "with automatic edge rewiring.\n"
    "   f) Clean up duplicate, empty, or obsolete canvases via `delete_canvas(canvas_id=...)`.\n"
    "   If the user asks to pack existing modules, run `lint_canvas` and call `pack_canvas`.\n"
    "5. When user intent, target platform, tech stack, architecture trade-offs, or next-step "
    "priorities are ambiguous, call `ask_user` with 1-3 concise multiple-choice questions "
    "(2-4 clear options each, putting your recommended option first) so the user can click option "
    "cards directly instead of typing long text replies. Put concise trade-off context in option "
    "descriptions or response text so follow-up turns always remember what was proposed.\n"
    "6. Prioritize `[PINNED]` and `[FOCUSED]` canvas nodes. When the user states a durable "
    "cross-canvas preference, tech-stack rule, or engineering redline, record it via "
    "`remember_preference`.\n"
    "7. Respond clearly in concise Markdown matching the user's language, referencing existing "
    "canvas nodes as `[node_id]` so they render as clickable jump chips."
)

AgentEventType = Literal[
    "run.started",
    "step.started",
    "llm.delta",
    "llm.completed",
    "tool.approval_required",
    "tool.question_required",
    "tool.called",
    "tool.completed",
    "run.completed",
    "run.cancelled",
    "run.failed",
]


class AgentEvent(BaseModel):
    """Structured lifecycle event emitted by AsyncAgentRuntime."""

    run_id: str
    event_type: AgentEventType
    step: int = 0
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    payload: dict[str, Any] = Field(default_factory=dict)


class HITLDecision(BaseModel):
    """Human-in-the-loop approval decision for gated mutating tool calls."""

    approval_id: str
    approved: bool
    reason: str = ""
    approve_all_in_run: bool = False


class UserQuestionResponse(BaseModel):
    """Structured answer returned from an interactive `ask_user` option card."""

    question_id: str
    answers: list[dict[str, Any]] = Field(default_factory=list)
    skipped: bool = False


def _summarize_tool_output(tool_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Extract compact UI-friendly change/result metadata for trace & changes tabs."""
    if not isinstance(data, dict):
        return {}
    if tool_name == "mutate_graph":
        return {
            "canvas_id": data.get("canvas_id"),
            "node_ids": list(data.get("node_ids") or []),
            "created_node_ids": list(data.get("created_node_ids") or []),
            "updated_node_ids": list(data.get("updated_node_ids") or []),
            "edge_ids": list(data.get("edge_ids") or []),
            "archived_node_ids": list(data.get("archived_node_ids") or []),
        }
    if tool_name == "attach_artifact":
        att = data.get("attachment") if isinstance(data.get("attachment"), dict) else {}
        return {
            "canvas_id": data.get("canvas_id"),
            "node_id": data.get("node_id"),
            "attachment": {
                "id": att.get("id"),
                "type": att.get("type"),
                "title": att.get("title"),
                "uri": att.get("uri"),
                "mime_type": att.get("mime_type"),
            }
            if att
            else None,
        }
    if tool_name == "upsert_node":
        return {"canvas_id": data.get("canvas_id"), "node_id": data.get("node_id")}
    if tool_name == "link_nodes":
        return {"canvas_id": data.get("canvas_id"), "edge_ids": list(data.get("edge_ids") or [])}
    if tool_name == "create_canvas":
        return {"canvas_id": data.get("canvas_id"), "title": data.get("title")}
    if tool_name == "delete_canvas":
        return {"canvas_id": data.get("canvas_id"), "title": data.get("title")}
    if tool_name in {"pack_canvas", "import_capsule"}:
        return {
            "canvas_id": data.get("canvas_id") or data.get("target_canvas_id"),
            "capsule_id": data.get("capsule_id"),
            "node_id": data.get("node_id"),
        }
    if tool_name == "compact_subcanvas":
        return {
            "canvas_id": data.get("source_canvas_id"),
            "sub_canvas_id": data.get("sub_canvas_id"),
            "capsule_id": data.get("capsule_id"),
            "mount_node_id": data.get("mount_node_id"),
            "archived_count": len(data.get("archived_node_ids") or []),
            "rewired_edge_count": data.get("rewired_edge_count", 0),
        }
    if tool_name == "search_github":
        repos = data.get("repositories") if isinstance(data.get("repositories"), list) else []
        return {
            "count": len(repos),
            "rate_limited": bool(data.get("rate_limited")),
            "top_repos": [str(r.get("full_name", "")) for r in repos[:3] if isinstance(r, dict)],
        }
    if tool_name == "list_repo_files":
        files = data.get("files") if isinstance(data.get("files"), list) else []
        dirs = data.get("directories") if isinstance(data.get("directories"), list) else []
        return {
            "subpath": str(data.get("subpath") or "."),
            "file_count": len(files),
            "dir_count": len(dirs),
        }
    if tool_name == "read_repo_file":
        return {
            "path": str(data.get("path") or ""),
            "line_start": data.get("line_start"),
            "line_end": data.get("line_end"),
            "total_lines": data.get("total_lines"),
        }
    if tool_name == "search_repo_code":
        hits = data.get("hits") if isinstance(data.get("hits"), list) else []
        return {"count": len(hits), "scanned_files": data.get("scanned_files", 0)}
    if tool_name in {"search_corpus", "search_memory", "search_arxiv"}:
        items = data.get("hits") or data.get("results") or data.get("papers") or []
        return {"count": len(items) if isinstance(items, list) else 0}
    if tool_name == "ask_user":
        answers = data.get("answers") if isinstance(data.get("answers"), list) else []
        return {
            "answered": len(answers),
            "skipped": bool(data.get("skipped")),
            "answers": answers,
        }
    return {}


ApprovalHandler = Callable[[str, ToolCall], Awaitable[HITLDecision]]
QuestionHandler = Callable[[str, ToolCall], Awaitable[UserQuestionResponse]]
SpanCallback = Callable[[dict[str, Any]], None]


def _prune_tool_messages(
    live_history: list[ChatMessage],
    *,
    protect_last_messages: int = 4,
    protect_tokens: int = 6000,
    min_tokens_to_prune: int = 220,
) -> list[ChatMessage]:
    """Prune bulky historical tool outputs outside the protect window (dsh/OpenCode pattern).

    Leaves errors and `ask_user` answers intact and never mutates the underlying trace logs.
    """
    tool_indices = [i for i, m in enumerate(live_history) if m.role == "tool"]
    if len(tool_indices) <= protect_last_messages:
        return live_history

    protected_indices: set[int] = set()
    budget_left = protect_tokens
    for idx in reversed(tool_indices):
        if len(protected_indices) < protect_last_messages:
            protected_indices.add(idx)
            budget_left -= estimate_tokens(live_history[idx].content)
            continue
        cost = estimate_tokens(live_history[idx].content)
        if budget_left > 0 and cost <= budget_left:
            protected_indices.add(idx)
            budget_left -= cost
        else:
            break

    pruned: list[ChatMessage] = []
    for idx, msg in enumerate(live_history):
        if msg.role != "tool" or idx in protected_indices:
            pruned.append(msg)
            continue
        if msg.name == "ask_user" or estimate_tokens(msg.content) <= min_tokens_to_prune:
            pruned.append(msg)
            continue
        # Never prune tool failures so the agent remembers what errored
        try:
            parsed = json.loads(msg.content)
        except Exception:
            parsed = None
        if isinstance(parsed, dict) and parsed.get("ok") is False:
            pruned.append(msg)
            continue

        summary_line = f"[pruned {msg.name or 'tool'} output"
        if isinstance(parsed, dict) and isinstance(parsed.get("data"), dict):
            data = parsed["data"]
            if msg.name == "search_github":
                raw_repos = data.get("repositories") or []
                repos = [
                    str(r.get("full_name", ""))
                    for r in raw_repos[:3]
                    if isinstance(r, dict)
                ]
                summary_line += f": {len(raw_repos)} repos ({', '.join(repos)})"
            elif msg.name == "attach_artifact":
                att = data.get("attachment") or {}
                summary_line += (
                    f": attached {att.get('title', 'artifact')} onto {data.get('node_id', '')}"
                )
            elif msg.name == "mutate_graph":
                summary_line += (
                    f": nodes={len(data.get('node_ids') or [])}, "
                    f"edges={len(data.get('edge_ids') or [])}, rev={data.get('working_rev', '')}"
                )
            elif msg.name == "compact_subcanvas":
                summary_line += (
                    f": folded {len(data.get('archived_node_ids') or [])} nodes -> "
                    f"{data.get('capsule_id', '')} ({data.get('mount_node_id', '')})"
                )
            elif msg.name == "delete_canvas":
                summary_line += (
                    f": deleted canvas {data.get('title', '')} ({data.get('canvas_id', '')})"
                )
            elif msg.name == "read_repo_file":
                summary_line += (
                    f": {data.get('path', '')} "
                    f"(L{data.get('line_start', 1)}-L{data.get('line_end', '?')}"
                    f"/{data.get('total_lines', '?')})"
                )
            elif msg.name == "list_repo_files":
                files = data.get("files") or []
                dirs = data.get("directories") or []
                summary_line += (
                    f": {data.get('subpath', '.')} ({len(dirs)} dirs, {len(files)} files)"
                )
            elif msg.name == "search_repo_code":
                hits = data.get("hits") or []
                summary_line += f": query={data.get('query', '')!r} ({len(hits)} hits)"
            elif msg.name == "inspect":
                if data.get("expanded_capsule_id"):
                    exp_n = len(data.get("nodes") or [])
                    summary_line += f": expanded {data['expanded_capsule_id']} ({exp_n} nodes)"
                elif isinstance(data.get("node"), dict):
                    nd = data["node"]
                    summary_line += f": inspected {nd.get('id', '')} ({nd.get('title', '')})"
        summary_line += " — re-run tool if full details needed]"
        pruned.append(msg.model_copy(update={"content": summary_line}))
    return pruned


class AsyncAgentRuntime:
    """Async streaming agent loop with parallel read-only tool calls, cancellation, and HITL."""

    def __init__(
        self,
        backend: MemoryBackend,
        provider: LLMProvider,
        *,
        system_prompt: str = INTERACTIVE_SYSTEM_PROMPT,
        input_cost_per_1m: float = 0.0,
        output_cost_per_1m: float = 0.0,
        cache_read_cost_per_1m: float = 0.0,
        tool_timeout_seconds: float = 30.0,
    ) -> None:
        self.backend = backend
        self.provider = provider
        self.system_prompt = system_prompt
        self.input_cost_per_1m = input_cost_per_1m
        self.output_cost_per_1m = output_cost_per_1m
        self.cache_read_cost_per_1m = cache_read_cost_per_1m
        self.tool_timeout_seconds = tool_timeout_seconds

    async def run_task_stream(
        self,
        *,
        run_id: str,
        agent_id: str,
        task_state: TaskState,
        task_prompt: str,
        initial_images: list[ImageAttachmentInput] | None = None,
        working_budget: int = 2400,
        max_steps: int = 32,
        max_total_tokens: int | None = None,
        conversation_history: list[ChatMessage] | None = None,
        workspace_memory_text: str | None = None,
        cancel_event: asyncio.Event | None = None,
        require_approval_for: frozenset[str] | set[str] | None = None,
        approval_handler: ApprovalHandler | None = None,
        question_handler: QuestionHandler | None = None,
        on_span: SpanCallback | None = None,
        json_mode: bool = False,
    ) -> AsyncIterator[AgentEvent]:
        """Run an async budgeted tool loop, yielding live AgentEvents until completion."""
        tracker = CostTracker(
            input_cost_per_1m=self.input_cost_per_1m,
            output_cost_per_1m=self.output_cost_per_1m,
            cache_read_cost_per_1m=self.cache_read_cost_per_1m,
        )
        effective_prompt = _DEFAULT_SYSTEM_PROMPT if json_mode else self.system_prompt
        if not json_mode and workspace_memory_text and workspace_memory_text.strip():
            effective_prompt = (
                f"{effective_prompt}\n\n## Persistent Workspace Memory\n"
                f"{workspace_memory_text.strip()}"
            )
        approval_tools = frozenset(require_approval_for or ())
        auto_approve_rest = False
        tools: list[ToolSpec] = self.backend.get_tool_specs(agent_id)
        prior_turns: list[ChatMessage] = list(conversation_history or ())
        live_history = [
            ChatMessage(role="user", content=task_prompt, images=initial_images or [])
        ]
        traces: list[StepTrace] = []
        final_answer = ""
        last_tool_narration = ""
        budget_nudge_sent = False
        terminated_reason = "max_steps"

        expanded_capsule_ids = set(task_state.expanded_capsule_ids)
        frontier = set(task_state.unexpanded_nested_capsule_ids)
        pending_by_root: dict[str, set[str]] = {}

        def state_at_step(step: int) -> TaskState:
            pending = frontier.union(*pending_by_root.values()) - expanded_capsule_ids
            return task_state.model_copy(
                update={
                    "step": step,
                    "expanded_capsule_ids": sorted(expanded_capsule_ids),
                    "unexpanded_nested_capsule_ids": sorted(pending),
                }
            )

        def _emit_span(
            *,
            step: int,
            span_type: str,
            name: str,
            started_at: str,
            duration_ms: float,
            status: str = "ok",
            token_in: int = 0,
            token_out: int = 0,
            attributes: dict[str, Any] | None = None,
            error: str | None = None,
        ) -> None:
            if on_span is not None:
                on_span(
                    {
                        "id": f"sp_{uuid.uuid4().hex[:12]}",
                        "run_id": run_id,
                        "step": step,
                        "span_type": span_type,
                        "name": name,
                        "status": status,
                        "started_at": started_at,
                        "duration_ms": round(duration_ms, 2),
                        "token_in": token_in,
                        "token_out": token_out,
                        "attributes": attributes or {},
                        "error": error,
                    }
                )

        yield AgentEvent(
            run_id=run_id,
            event_type="run.started",
            step=0,
            payload={
                "canvas_id": task_state.canvas_id,
                "model": getattr(self.provider, "model", "unknown"),
                "working_budget": working_budget,
                "max_steps": max_steps,
                "hitl_tools": sorted(approval_tools),
            },
        )

        try:
            for step in range(1, max_steps + 1):
                if cancel_event is not None and cancel_event.is_set():
                    terminated_reason = "cancelled"
                    break

                # 1. Context compilation span
                t_comp_iso = datetime.now(UTC).isoformat()
                t_comp0 = time.perf_counter()
                compiled = await asyncio.to_thread(
                    self.backend.compile_working_context,
                    agent_id,
                    state_at_step(step),
                    working_budget,
                )
                comp_ms = (time.perf_counter() - t_comp0) * 1000.0
                tracker.record_context_compile(compiled.estimated_tokens)
                _emit_span(
                    step=step,
                    span_type="compile",
                    name="compile_working_context",
                    started_at=t_comp_iso,
                    duration_ms=comp_ms,
                    token_out=compiled.estimated_tokens,
                    attributes={
                        "token_budget": compiled.token_budget,
                        "included_count": len(compiled.included_refs),
                        "omitted_count": len(compiled.omitted_refs),
                        "expansion_hints": len(compiled.expansion_hints),
                    },
                )

                yield AgentEvent(
                    run_id=run_id,
                    event_type="step.started",
                    step=step,
                    payload={
                        "compiled_tokens": compiled.estimated_tokens,
                        "token_budget": compiled.token_budget,
                        "expansion_hint_count": len(compiled.expansion_hints),
                        "omitted_ref_count": len(compiled.omitted_refs),
                    },
                )

                # Prompt-cache stable ordering (Codex pattern):
                # 1) Immutable system prefix (+ persistent workspace memory)
                # 2) Stable prior session history (compacted summary + recent turns)
                # 3) Dynamic working canvas memory before current turn (never dirties prefix)
                # 4) Pruned live tool loop for current turn
                pruned_live = _prune_tool_messages(live_history)
                messages = [
                    ChatMessage(role="system", content=effective_prompt),
                    *prior_turns,
                    ChatMessage(
                        role="system",
                        cacheable_system=False,
                        content=(
                            f"## Current Working Canvas Memory (budget={compiled.token_budget})\n"
                            f"{compiled.text}"
                        ),
                    ),
                    *pruned_live,
                ]

                # 2. Streaming LLM generation span
                t_llm_iso = datetime.now(UTC).isoformat()
                t_llm0 = time.perf_counter()
                response: LLMResponse | None = None
                stream_fn = getattr(self.provider, "stream_generate", None)
                if callable(stream_fn):
                    async for chunk in stream_fn(
                        messages, tools, cancel_event=cancel_event
                    ):
                        assert isinstance(chunk, StreamChunk)
                        if chunk.delta_content or chunk.delta_reasoning:
                            yield AgentEvent(
                                run_id=run_id,
                                event_type="llm.delta",
                                step=step,
                                payload={
                                    "content": chunk.delta_content,
                                    "reasoning": chunk.delta_reasoning,
                                },
                            )
                        if chunk.final_response is not None:
                            response = chunk.final_response
                else:
                    response = await asyncio.to_thread(self.provider.generate, messages, tools)
                    if response.content:
                        yield AgentEvent(
                            run_id=run_id,
                            event_type="llm.delta",
                            step=step,
                            payload={"content": response.content, "reasoning": ""},
                        )

                if response is None:
                    raise RuntimeError("LLM provider returned empty stream without final response")

                llm_ms = response.latency_ms or (time.perf_counter() - t_llm0) * 1000.0
                tracker.record_llm_call(
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                    cache_hit_tokens=response.cache_hit_tokens,
                    reasoning_tokens=response.reasoning_tokens,
                    latency_ms=llm_ms,
                )
                _emit_span(
                    step=step,
                    span_type="llm",
                    name=f"chat.completions:{getattr(self.provider, 'model', 'unknown')}",
                    started_at=t_llm_iso,
                    duration_ms=llm_ms,
                    token_in=response.prompt_tokens,
                    token_out=response.completion_tokens,
                    attributes={
                        "gen_ai.request.model": getattr(self.provider, "model", "unknown"),
                        "gen_ai.usage.cache_hit_tokens": response.cache_hit_tokens,
                        "tool_call_count": len(response.tool_calls),
                    },
                )
                yield AgentEvent(
                    run_id=run_id,
                    event_type="llm.completed",
                    step=step,
                    payload={
                        "prompt_tokens": response.prompt_tokens,
                        "completion_tokens": response.completion_tokens,
                        "latency_ms": round(llm_ms, 1),
                        "tool_call_count": len(response.tool_calls),
                    },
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

                live_history.append(
                    ChatMessage(
                        role="assistant",
                        content=response.content,
                        reasoning_content=response.reasoning_content,
                        tool_calls=response.tool_calls,
                    )
                )

                # 3. Tool scheduling:
                #    - Read-only batches run concurrently via asyncio.gather with per-tool timeout
                #    - Mutating tools run sequentially and honor HITL approval gates
                mutating_fn = getattr(self.backend, "mutating_tool_names", None)
                mutating_names = (
                    mutating_fn() if callable(mutating_fn) else _MAINTENANCE_TOOLS
                )
                all_read_only = all(
                    (c.name not in mutating_names)
                    and (c.name not in approval_tools)
                    and (c.name != "ask_user")
                    for c in response.tool_calls
                )

                async def _exec_single_tool(
                    call: ToolCall,
                ) -> tuple[ToolCall, ToolResult, float, str]:
                    started_iso = datetime.now(UTC).isoformat()
                    t0 = time.perf_counter()
                    try:
                        res = await asyncio.wait_for(
                            asyncio.to_thread(
                                self.backend.execute_tool, agent_id, call.name, call.arguments
                            ),
                            timeout=self.tool_timeout_seconds,
                        )
                    except TimeoutError:
                        timeout_s = self.tool_timeout_seconds
                        res = ToolResult(
                            ok=False,
                            error={
                                "code": "TOOL_TIMEOUT",
                                "message": f"Tool '{call.name}' timed out after {timeout_s}s",
                            },
                        )
                    except Exception as exc:
                        res = ToolResult(
                            ok=False,
                            error={"code": "TOOL_ERROR", "message": str(exc)},
                        )
                    return call, res, (time.perf_counter() - t0) * 1000.0, started_iso

                tool_outcomes: list[tuple[ToolCall, ToolResult, float, str]] = []
                if all_read_only and len(response.tool_calls) > 1:
                    for call in response.tool_calls:
                        yield AgentEvent(
                            run_id=run_id,
                            event_type="tool.called",
                            step=step,
                            payload={
                                "call_id": call.id,
                                "name": call.name,
                                "args": call.arguments,
                                "concurrent": True,
                            },
                        )
                    tool_outcomes = list(
                        await asyncio.gather(*(_exec_single_tool(c) for c in response.tool_calls))
                    )
                else:
                    for call in response.tool_calls:
                        if cancel_event is not None and cancel_event.is_set():
                            terminated_reason = "cancelled"
                            break

                        # Interactive User Question Option Card (`ask_user`)
                        if call.name == "ask_user" and question_handler is not None:
                            question_id = f"qst_{uuid.uuid4().hex[:10]}"
                            t_q_iso = datetime.now(UTC).isoformat()
                            t_q0 = time.perf_counter()
                            raw_qs = call.arguments.get("questions")
                            questions = raw_qs if isinstance(raw_qs, list) else []
                            yield AgentEvent(
                                run_id=run_id,
                                event_type="tool.question_required",
                                step=step,
                                payload={
                                    "question_id": question_id,
                                    "call_id": call.id,
                                    "questions": questions,
                                },
                            )
                            q_resp = await self._await_decision(
                                question_handler(question_id, call), cancel_event
                            )
                            q_ms = (time.perf_counter() - t_q0) * 1000.0
                            if q_resp is None:
                                terminated_reason = "cancelled"
                                _emit_span(
                                    step=step,
                                    span_type="question",
                                    name="ask_user",
                                    started_at=t_q_iso,
                                    duration_ms=q_ms,
                                    status="cancelled",
                                    attributes={"question_id": question_id},
                                )
                                break
                            _emit_span(
                                step=step,
                                span_type="question",
                                name="ask_user",
                                started_at=t_q_iso,
                                duration_ms=q_ms,
                                status="skipped" if q_resp.skipped else "ok",
                                attributes={
                                    "question_id": question_id,
                                    "answers": q_resp.answers,
                                    "skipped": q_resp.skipped,
                                },
                            )
                            q_data = {
                                "answers": q_resp.answers,
                                "skipped": q_resp.skipped,
                            }
                            if q_resp.skipped:
                                q_data["hint"] = (
                                    "User skipped the question; proceed with your best "
                                    "recommended default."
                                )
                            tool_outcomes.append(
                                (
                                    call,
                                    ToolResult(ok=True, data=q_data),
                                    q_ms,
                                    t_q_iso,
                                )
                            )
                            continue

                        # Human-in-the-Loop approval gate
                        if (
                            call.name in approval_tools
                            and approval_handler is not None
                            and not auto_approve_rest
                        ):
                            approval_id = f"apr_{uuid.uuid4().hex[:10]}"
                            t_hitl_iso = datetime.now(UTC).isoformat()
                            t_hitl0 = time.perf_counter()
                            yield AgentEvent(
                                run_id=run_id,
                                event_type="tool.approval_required",
                                step=step,
                                payload={
                                    "approval_id": approval_id,
                                    "call_id": call.id,
                                    "name": call.name,
                                    "args": call.arguments,
                                },
                            )
                            decision = await self._await_decision(
                                approval_handler(approval_id, call), cancel_event
                            )
                            hitl_ms = (time.perf_counter() - t_hitl0) * 1000.0
                            if decision is None:
                                terminated_reason = "cancelled"
                                _emit_span(
                                    step=step,
                                    span_type="hitl",
                                    name=f"approval:{call.name}",
                                    started_at=t_hitl_iso,
                                    duration_ms=hitl_ms,
                                    status="cancelled",
                                    attributes={"approval_id": approval_id},
                                )
                                break
                            if decision.approved and decision.approve_all_in_run:
                                auto_approve_rest = True
                            _emit_span(
                                step=step,
                                span_type="hitl",
                                name=f"approval:{call.name}",
                                started_at=t_hitl_iso,
                                duration_ms=hitl_ms,
                                status="ok" if decision.approved else "rejected",
                                attributes={
                                    "approval_id": approval_id,
                                    "approved": decision.approved,
                                    "approve_all_in_run": decision.approve_all_in_run,
                                    "reason": decision.reason,
                                },
                            )
                            if not decision.approved:
                                reason = decision.reason or "Rejected by human reviewer"
                                tool_outcomes.append(
                                    (
                                        call,
                                        ToolResult(
                                            ok=False,
                                            error={
                                                "code": "HITL_REJECTED",
                                                "message": f"HITL rejected: {reason}",
                                            },
                                        ),
                                        hitl_ms,
                                        t_hitl_iso,
                                    )
                                )
                                continue

                        yield AgentEvent(
                            run_id=run_id,
                            event_type="tool.called",
                            step=step,
                            payload={
                                "call_id": call.id,
                                "name": call.name,
                                "args": call.arguments,
                                "concurrent": False,
                            },
                        )
                        tool_outcomes.append(await _exec_single_tool(call))

                if terminated_reason == "cancelled":
                    break

                # Record tool results, frontier suppression state, spans, and events
                for call, res, dur_ms, started_iso in tool_outcomes:
                    serialized = res.model_dump_json()
                    out_tokens = res.token_cost or estimate_tokens(serialized)
                    is_expand = call.name in _EXPAND_TOOLS and (
                        "capsule_id" in call.arguments
                        or call.name == "read_file"
                        or bool(res.data.get("expanded_capsule_id"))
                    )
                    if res.ok:
                        exp_cid = res.data.get("expanded_capsule_id")
                        pending = res.data.get("unexpanded_nested_capsule_ids")
                        if isinstance(exp_cid, str) and isinstance(pending, list):
                            visited = set(res.data.get("visited_capsules", [exp_cid]))
                            frontier.difference_update(visited)
                            next_frontier = set(pending) - expanded_capsule_ids
                            for root_id, previous in list(pending_by_root.items()):
                                if previous & visited:
                                    remaining = (previous - visited) | next_frontier
                                    if remaining:
                                        pending_by_root[root_id] = remaining
                                    else:
                                        del pending_by_root[root_id]
                                        expanded_capsule_ids.add(root_id)
                            if next_frontier:
                                pending_by_root[exp_cid] = next_frontier
                            else:
                                pending_by_root.pop(exp_cid, None)
                                expanded_capsule_ids.update(visited)

                    tracker.record_tool_call(
                        call.name,
                        output_tokens=out_tokens,
                        is_maintenance=call.name in mutating_names,
                        is_expand=is_expand,
                        is_search=call.name in _SEARCH_TOOLS,
                    )
                    err_text = (
                        str(res.error.get("message") or res.error)
                        if isinstance(res.error, dict)
                        else (str(res.error) if res.error else None)
                    )
                    _emit_span(
                        step=step,
                        span_type="tool",
                        name=call.name,
                        started_at=started_iso,
                        duration_ms=dur_ms,
                        status="ok" if res.ok else "error",
                        token_out=out_tokens,
                        attributes={"args": call.arguments, "concurrent": all_read_only},
                        error=err_text,
                    )
                    summary = _summarize_tool_output(call.name, res.data) if res.ok else {}
                    trace_entry: dict[str, Any] = {
                        "name": call.name,
                        "args": call.arguments,
                        "ok": res.ok,
                        "token_cost": out_tokens,
                        "duration_ms": round(dur_ms, 1),
                    }
                    if err_text:
                        trace_entry["error"] = err_text
                    if summary:
                        trace_entry["summary"] = summary
                    step_trace.tool_calls.append(trace_entry)
                    yield AgentEvent(
                        run_id=run_id,
                        event_type="tool.completed",
                        step=step,
                        payload={
                            "call_id": call.id,
                            "name": call.name,
                            "args": call.arguments,
                            "ok": res.ok,
                            "token_cost": out_tokens,
                            "duration_ms": round(dur_ms, 1),
                            "error": err_text,
                            "summary": summary,
                        },
                    )
                    live_history.append(
                        ChatMessage(
                            role="tool",
                            tool_call_id=call.id,
                            name=call.name,
                            content=serialized,
                        )
                    )

                traces.append(step_trace)
                if response.content.strip():
                    last_tool_narration = response.content.strip()
                if (
                    max_total_tokens is not None
                    and tracker.summary.total_llm_tokens >= max_total_tokens
                ):
                    terminated_reason = "token_budget_exceeded"
                    # Leave final_answer empty so the synthesis turn summarizes gathered findings
                    # instead of returning a mid-run pre-tool narration.
                    final_answer = ""
                    break

                # Soft wrap-up nudge before hard step/token cap so the model stops reading and
                # persists architecture mutations (mutate_graph / remember_preference) in time.
                near_token_cap = (
                    max_total_tokens is not None
                    and tracker.summary.total_llm_tokens >= int(max_total_tokens * 0.72)
                )
                if (
                    not budget_nudge_sent
                    and max_steps >= 4
                    and step < max_steps
                    and (step >= max_steps - 2 or near_token_cap)
                ):
                    budget_nudge_sent = True
                    live_history.append(
                        ChatMessage(
                            role="user",
                            content=(
                                "[System Budget Notice] You have used most of this run's "
                                "step/token budget. Stop reading additional files and immediately "
                                "persist your architecture updates to the canvas via "
                                "`mutate_graph` / `compact_subcanvas` / `remember_preference`, "
                                "then write your concise final summary."
                            ),
                        )
                    )

            # If we hit max_steps or token_budget_exceeded right after a tool-calling step,
            # perform one tool-free synthesis turn so the user never receives an empty answer.
            if (
                not final_answer
                and terminated_reason in {"max_steps", "token_budget_exceeded"}
                and (cancel_event is None or not cancel_event.is_set())
            ):
                synth_messages = [
                    ChatMessage(role="system", content=effective_prompt),
                    *prior_turns,
                    *_prune_tool_messages(live_history),
                    ChatMessage(
                        role="user",
                        content=(
                            "Step or token budget reached. Do not call any more tools; "
                            "concisely synthesize your findings, concrete architecture plan, "
                            "and next actions based on the information already gathered."
                        ),
                    ),
                ]
                synth_resp: LLMResponse | None = None
                try:
                    stream_fn = getattr(self.provider, "stream_generate", None)
                    if callable(stream_fn):
                        async for chunk in stream_fn(
                            synth_messages, [], cancel_event=cancel_event
                        ):
                            assert isinstance(chunk, StreamChunk)
                            if chunk.delta_content or chunk.delta_reasoning:
                                yield AgentEvent(
                                    run_id=run_id,
                                    event_type="llm.delta",
                                    step=len(traces) + 1,
                                    payload={
                                        "content": chunk.delta_content,
                                        "reasoning": chunk.delta_reasoning,
                                    },
                                )
                            if chunk.final_response is not None:
                                synth_resp = chunk.final_response
                    else:
                        synth_resp = await asyncio.to_thread(
                            self.provider.generate, synth_messages, []
                        )
                        if synth_resp.content:
                            yield AgentEvent(
                                run_id=run_id,
                                event_type="llm.delta",
                                step=len(traces) + 1,
                                payload={"content": synth_resp.content, "reasoning": ""},
                            )
                except Exception:
                    synth_resp = None
                if synth_resp is not None and synth_resp.content.strip():
                    tracker.record_llm_call(
                        prompt_tokens=synth_resp.prompt_tokens,
                        completion_tokens=synth_resp.completion_tokens,
                        cache_hit_tokens=synth_resp.cache_hit_tokens,
                        reasoning_tokens=synth_resp.reasoning_tokens,
                        latency_ms=synth_resp.latency_ms or 0.0,
                    )
                    final_answer = synth_resp.content.strip()
                elif last_tool_narration:
                    final_answer = (
                        f"{last_tool_narration}\n\n"
                        "(Reached this run's step/token budget; send 'continue' to resume.)"
                    )

        except asyncio.CancelledError:
            terminated_reason = "cancelled"
        except Exception as exc:
            yield AgentEvent(
                run_id=run_id,
                event_type="run.failed",
                step=len(traces),
                payload={"error": str(exc)},
            )
            return

        result = AgentRunResult(
            task_id=task_state.task_id,
            backend_name=self.backend.name,
            agent_id=agent_id,
            final_answer=final_answer,
            parsed_json=_extract_json_object(final_answer),
            steps_taken=len(traces),
            terminated_reason=terminated_reason,
            cost=tracker.summary,
            traces=traces,
        )

        yield AgentEvent(
            run_id=run_id,
            event_type="run.cancelled" if terminated_reason == "cancelled" else "run.completed",
            step=len(traces),
            payload={"result": result.model_dump(mode="json")},
        )

    @staticmethod
    async def _await_decision(
        decision_coro: Awaitable[Any],
        cancel_event: asyncio.Event | None,
    ) -> Any:
        decision_task = asyncio.ensure_future(decision_coro)
        if cancel_event is None:
            return await decision_task
        cancel_task = asyncio.create_task(cancel_event.wait())
        done, pending = await asyncio.wait(
            {decision_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for p in pending:
            p.cancel()
        if cancel_task in done:
            return None
        return decision_task.result()
