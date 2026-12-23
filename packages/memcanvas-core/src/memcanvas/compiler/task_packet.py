"""Build a coding task from scoped canvas context and its mandatory contracts."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from pydantic import BaseModel, Field

from memcanvas.domain.errors import (
    InvalidReferenceError,
    NotFoundError,
    PermissionDeniedError,
    RevisionConflictError,
)
from memcanvas.domain.models import CompiledContext, EdgeRelation, Node, NodeRef
from memcanvas.engine.artifacts import (
    default_allowed_code_roots,
    load_workspace_repo_root,
    resolve_code_ref_path,
)
from memcanvas.engine.composition import estimate_tokens
from memcanvas.engine.memory import DEFAULT_MEMORY_MAX_CHARS, read_workspace_memory
from memcanvas.engine.repo_sync import _is_git_repo, checkout_reference
from memcanvas.workspace import MemCanvasWorkspace

_CONTRACTUAL_RELATIONS = {"contradicts", "qualifies", "supersedes"}
_LINE_ANCHOR = re.compile(r"#L([0-9]+)(?:-L?([0-9]+))?$")


class EdgeCaveat(BaseModel):
    edge_id: str
    relation: EdgeRelation
    src_ref: str
    src_summary: str
    dst_ref: str
    dst_summary: str
    rationale: str


class CapsuleCaveat(BaseModel):
    capsule_id: str
    import_node_id: str
    ref: str
    summary: str


class CodingReference(BaseModel):
    node_id: str
    node_title: str
    path: str
    line_start: int | None = None
    line_end: int | None = None

    @property
    def location(self) -> str:
        if self.line_start is None:
            return self.path
        lines = str(self.line_start)
        if self.line_end is not None and self.line_end != self.line_start:
            lines += f"-{self.line_end}"
        return f"{self.path}:{lines}"


class PacketBudget(BaseModel):
    context_budget: int
    rendered_tokens: int
    compiled_context_tokens: int
    caveat_tokens: int
    code_ref_tokens: int
    memory_tokens: int
    overhead_tokens: int
    context_omitted_refs: int
    memory_truncated: bool


class CodingTaskPacket(BaseModel):
    canvas_id: str
    canvas_title: str
    working_rev: int
    repo_root: Path
    prompt: str
    focused_node_id: str | None
    compiled_context: CompiledContext
    code_refs: list[CodingReference]
    caveats: list[EdgeCaveat | CapsuleCaveat]
    workspace_memory: str
    ride_along: list[dict[str, str]] = Field(default_factory=list)
    rendered_prompt: str
    budget: PacketBudget


def _concise(text: str, limit: int = 240) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _summary(node: Node) -> str:
    content = _concise(node.content)
    return f"{_concise(node.title, 100)} — {content}" if content else _concise(node.title, 100)


def build_coding_task_packet(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    actor_id: str,
    canvas_id: str,
    *,
    prompt: str,
    focused_node_id: str | None = None,
    working_budget: int = 1600,
    workdir: Path | None = None,
    read_only_folder: Path | None = None,
    read_only: bool = False,
    ambient_rules: str = "",
    bot_persona: str = "",
    conversation_history: str = "",
    attachments_section: str = "",
) -> CodingTaskPacket:
    bound = load_workspace_repo_root(workspace_dir)
    repo_root = read_only_folder or workdir or bound
    if read_only_folder is None and (
        bound is None or repo_root is None or not _is_git_repo(repo_root)
    ):
        raise InvalidReferenceError("Code Mode requires a bound Git repository.")

    canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
    nodes = {node.id: node for node in workspace.store.context_nodes(canvas_id)}
    # An explicitly selected migration target can still be edited after a supersedes
    # link. It is not an ambient rule. Keep its contractual caveats and source refs.
    if focused_node_id and focused_node_id not in nodes:
        try:
            target = workspace.store.get_working_node(canvas_id, focused_node_id)
            if target.kind == "module" and workspace.store.accepted_source(target):
                nodes[target.id] = target
        except NotFoundError:
            pass
    focus = nodes.get(focused_node_id) if focused_node_id else None
    if focused_node_id and (focus is None or focus.status != "active"):
        raise InvalidReferenceError(f"Focused node '{focused_node_id}' is unavailable.")

    context = workspace.compiler.compile(
        actor_id,
        canvas_id,
        query=prompt,
        token_budget=working_budget,
        focused_node_ids=[focused_node_id] if focused_node_id else (),
    )

    @cache
    def summarize_ref(uri: str, *, exported_caveat: bool = False) -> str:
        try:
            ref = NodeRef.parse(uri)
            if not (exported_caveat or workspace.scope.has_role(actor_id, ref.canvas_id, "read")):
                return ""
            node = workspace.store.resolve_node_ref(uri)
            active = node.status == "active" and workspace.store.accepted_source(node)
            return _summary(node) if active else ""
        except (InvalidReferenceError, NotFoundError):
            return ""

    neighbors: set[str] = set()
    caveats: list[EdgeCaveat | CapsuleCaveat] = []
    redlines: list[str] = []
    visible = {n.id for n in nodes.values() if n.status == "active"}
    for edge in workspace.store.context_edges(canvas_id, visible):
        if focus:
            src, dst = NodeRef.parse(edge.src_ref), NodeRef.parse(edge.dst_ref)
            if src.canvas_id == canvas_id and dst.canvas_id == canvas_id:
                if src.node_id == focus.id:
                    neighbors.add(dst.node_id)
                if dst.node_id == focus.id:
                    neighbors.add(src.node_id)
        if edge.relation in _CONTRACTUAL_RELATIONS:
            item = EdgeCaveat(
                edge_id=edge.id,
                relation=edge.relation,
                src_ref=edge.src_ref,
                src_summary=summarize_ref(edge.src_ref),
                dst_ref=edge.dst_ref,
                dst_summary=summarize_ref(edge.dst_ref),
                rationale=_concise(edge.rationale),
            )
            caveats.append(item)
            line = (
                f"- **{item.relation}** `{item.src_ref}` ({item.src_summary or 'unavailable'}) → "
                f"`{item.dst_ref}` ({item.dst_summary or 'unavailable'})"
            )
            redlines.append(f"{line}. {item.rationale}" if item.rationale else line)

    for imp in workspace.store.list_canvas_imports(canvas_id):
        imported = nodes.get(imp.target_node_id)
        if imported is None or imported.status != "active":
            continue
        capsule = workspace.store.get_capsule(imp.capsule_id)
        for uri in capsule.system_caveat_refs:
            # The imported contract explicitly exports these references.
            summary = summarize_ref(uri, exported_caveat=True)
            caveats.append(
                CapsuleCaveat(
                    capsule_id=capsule.id, import_node_id=imported.id, ref=uri, summary=summary
                )
            )
            redlines.append(
                f"- Capsule `{capsule.id}` system caveat `{uri}`"
                + (f" — {summary}" if summary else " — summary unavailable")
            )

    ordered_nodes = sorted(
        (node for node in nodes.values() if node.status == "active" or node == focus),
        key=lambda node: (node.id != focused_node_id, node.id not in neighbors, node.id),
    )
    references: list[CodingReference] = []
    allowed_roots = default_allowed_code_roots(workspace_dir)
    for node in ordered_nodes:
        for attachment in node.attachments:
            if attachment.type != "code_ref" or bound is None:
                continue
            try:
                if repo_root != bound:
                    mapped = checkout_reference(attachment, bound, repo_root)
                    path = Path(mapped.uri)
                else:
                    path = resolve_code_ref_path(
                        attachment.uri, base_dir=workspace_dir, allowed_roots=allowed_roots
                    )
            except (OSError, ValueError, PermissionDeniedError):
                continue
            display_path = (
                path.relative_to(repo_root).as_posix()
                if path.is_relative_to(repo_root)
                else str(path)
            )
            anchor = _LINE_ANCHOR.search(attachment.uri)
            start, end = attachment.line_start, attachment.line_end
            if start is None and anchor:
                start = int(anchor[1])
                if end is None and anchor[2]:
                    end = int(anchor[2])
            references.append(
                CodingReference(
                    node_id=node.id,
                    node_title=node.title,
                    path=display_path,
                    line_start=start,
                    line_end=end,
                )
            )

    memory = read_workspace_memory(workspace_dir, max_chars=None).strip()
    memory_truncated = len(memory) > DEFAULT_MEMORY_MAX_CHARS
    if memory_truncated:
        memory = memory[:DEFAULT_MEMORY_MAX_CHARS].rstrip() + "\n… (truncated)"
    revision = workspace.canvas.get_canvas(actor_id, canvas_id).working_rev
    if revision != canvas.working_rev:
        raise RevisionConflictError(canvas_id, canvas.working_rev, revision)
    code_lines = "\n".join(f"- `{ref.location}` — {ref.node_title}" for ref in references)
    redline_text = "\n".join(redlines)
    instruction = (
        "Analyze only. Do not modify files, run shell commands, or request write/execution "
        "permissions (shell execution is disabled in read-only mode). Use read-only file "
        "inspection, search, or direct reasoning."
        if read_only else "Apply changes in the current checkout."
    )
    history = (
        f"## Prior Conversation History\n\n{conversation_history}\n\n"
        if conversation_history else ""
    )
    rendered = (
        f"# Coding task for {canvas.title}\n\n"
        f"Canvas `{canvas_id}`, revision {canvas.working_rev}. "
        f"{instruction}\n\n"
        f"{bot_persona + '\n\n' if bot_persona else ''}"
        f"{history}## User Task\n\n{prompt}\n\n"
        f"{f'{attachments_section}\n' if attachments_section else ''}"
        f"## Target Module & Code Refs\n\n"
        f"{f'Focus: {_summary(focus)} (`{focus.id}`).' if focus else 'Focus: canvas-wide.'}\n"
        f"{code_lines or 'No code references are mounted on the target canvas.'}\n\n"
        "## Mandatory Contractual Caveats\n\n"
        "You MUST NOT violate these architectural constraints. "
        "If the task conflicts with a redline, explain the conflict before changing code.\n\n"
        f"{redline_text or 'No active contractual caveats.'}\n\n"
        f"## Compiled Canvas Context\n\n{context.text}\n{ambient_rules}\n"
        f"## Workspace Rules (MEMORY.md)\n\n{memory or 'No persistent rules recorded.'}\n\n"
        "## Completion Output\n\n"
        "Report the files changed, verification run, and any new architectural decisions "
        "or caveats."
    )

    rendered_tokens = estimate_tokens(rendered)
    compiled_tokens = estimate_tokens(context.text)
    return CodingTaskPacket(
        canvas_id=canvas.id,
        canvas_title=canvas.title,
        working_rev=canvas.working_rev,
        repo_root=repo_root,
        prompt=prompt,
        focused_node_id=focused_node_id,
        compiled_context=context,
        code_refs=references,
        caveats=caveats,
        workspace_memory=memory,
        rendered_prompt=rendered,
        budget=PacketBudget(
            context_budget=context.token_budget,
            rendered_tokens=rendered_tokens,
            compiled_context_tokens=compiled_tokens,
            caveat_tokens=estimate_tokens(redline_text),
            code_ref_tokens=estimate_tokens(code_lines),
            memory_tokens=estimate_tokens(memory),
            overhead_tokens=rendered_tokens - compiled_tokens,
            context_omitted_refs=len(context.omitted_refs),
            memory_truncated=memory_truncated,
        ),
    )
