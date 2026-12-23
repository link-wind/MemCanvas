"""FilesystemBackend baseline: topic directories + Markdown files + README summaries + FTS5."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import MemCanvasError
from memcanvas.domain.models import CompiledContext
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime.protocol import TaskState, ToolResult, ToolSpec
from memcanvas.storage.sqlite_values import _sanitize_fts_query


class FilesystemBackend:
    """Strong practical engineering baseline using directories, Markdown notes, and READMEs.

    Uses the exact same SQLite FTS5 BM25 tokenizer as MemCanvas for fair retrieval comparison.
    """

    def __init__(self, root_dir: str | Path, *, name: str = "filesystem") -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.name = name
        self._fts = sqlite3.connect(":memory:", check_same_thread=False)
        self._fts.row_factory = sqlite3.Row
        self._fts.execute(
            """
            CREATE VIRTUAL TABLE fts_files USING fts5(
                rel_path UNINDEXED,
                content,
                tokenize='unicode61'
            )
            """
        )

    def close(self) -> None:
        self._fts.close()

    def write_markdown(self, rel_path: str, content: str) -> str:
        target = self._resolve_safe(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        norm = target.relative_to(self.root_dir).as_posix()
        self._fts.execute("DELETE FROM fts_files WHERE rel_path = ?", (norm,))
        self._fts.execute(
            "INSERT INTO fts_files (rel_path, content) VALUES (?, ?)", (norm, content)
        )
        self._fts.commit()
        return norm

    def compile_working_context(
        self,
        agent_id: str,
        task_state: TaskState,
        budget: int,
    ) -> CompiledContext:
        _ = agent_id
        files = sorted(
            p.relative_to(self.root_dir).as_posix()
            for p in self.root_dir.rglob("*.md")
            if p.is_file()
        )
        header = f"# Filesystem Workspace ({len(files)} markdown files)"
        sections = [header]
        used = estimate_tokens(header)
        included_refs: list[str] = []
        omitted_refs: list[str] = []
        warnings: list[str] = []

        # Prioritize README.md summaries first (fair filesystem counterpart to Capsule summaries).
        readmes = [f for f in files if f.endswith("README.md")]
        others = [f for f in files if not f.endswith("README.md")]

        tree_block = "## Directory Listing\n" + "\n".join(f"- {f}" for f in files)
        tree_cost = estimate_tokens(tree_block)
        if used + tree_cost <= budget // 2:
            sections.append(tree_block)
            used += tree_cost
        else:
            # On large corpora, provide compact per-directory file counts + README paths.
            dir_counts: dict[str, int] = {}
            for rel in files:
                parent = str(Path(rel).parent.as_posix())
                dir_counts[parent] = dir_counts.get(parent, 0) + 1
            compact = "## Directory Summary (truncated; use list_dir / search_files)\n" + "\n".join(
                f"- {d}/ ({cnt} files)" for d, cnt in sorted(dir_counts.items())
            )
            c_cost = estimate_tokens(compact)
            if used + c_cost <= budget:
                sections.append(compact)
                used += c_cost

        rendered_readmes: list[str] = []
        for rel in readmes:
            body = (self.root_dir / rel).read_text(encoding="utf-8")
            block = f"### {rel}\n{body}"
            cost = estimate_tokens(block)
            if used + cost <= budget:
                rendered_readmes.append(block)
                used += cost
                included_refs.append(rel)
            else:
                omitted_refs.append(rel)

        if rendered_readmes:
            sections.append("## Module READMEs\n" + "\n\n".join(rendered_readmes))

        omitted_refs.extend(others)
        if omitted_refs:
            warnings.append(
                f"{len(omitted_refs)} file(s) not expanded in working context; "
                "use read_file/search_files"
            )

        text = "\n\n".join(sections)
        return CompiledContext(
            canvas_id=task_state.canvas_id,
            token_budget=budget,
            estimated_tokens=min(budget, estimate_tokens(text)),
            text=text,
            included_refs=included_refs,
            omitted_refs=omitted_refs,
            warnings=warnings,
        )

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        _ = agent_id
        return [
            ToolSpec(
                name="list_dir",
                description="List markdown files and subdirectories under a workspace path.",
                parameters_schema={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                },
            ),
            ToolSpec(
                name="read_file",
                description=(
                    "Read a markdown file from the workspace (optionally sliced by line range)."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    "required": ["path"],
                },
            ),
            ToolSpec(
                name="write_file",
                description="Create or overwrite a markdown note file.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
            ),
            ToolSpec(
                name="summarize_dir",
                description="Write or update README.md summarizing a topic directory.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "dir_path": {"type": "string"},
                        "readme_content": {"type": "string"},
                    },
                    "required": ["dir_path", "readme_content"],
                },
            ),
            ToolSpec(
                name="search_files",
                description="Full-text BM25 search across workspace markdown files.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "path_prefix": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    "required": ["query"],
                },
            ),
        ]

    def execute_tool(
        self,
        agent_id: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolResult:
        _ = agent_id
        trace_id = f"tr_{uuid.uuid4().hex[:8]}"
        try:
            if tool_name == "list_dir":
                target = self._resolve_safe(args.get("path", ""))
                if not target.exists():
                    raise MemCanvasError(f"Directory not found: {args.get('path', '')}")
                entries = sorted(
                    p.relative_to(self.root_dir).as_posix()
                    for p in target.rglob("*")
                    if p.is_file()
                )
                data: dict[str, Any] = {"files": entries}
            elif tool_name == "read_file":
                target = self._resolve_safe(args["path"])
                if not target.is_file():
                    raise MemCanvasError(f"File not found: {args['path']}")
                lines = target.read_text(encoding="utf-8").splitlines()
                start = max(1, int(args.get("start_line", 1)))
                end = min(len(lines), int(args.get("end_line", len(lines) or 1)))
                snippet = "\n".join(lines[start - 1 : end])
                data = {"path": args["path"], "content": snippet}
            elif tool_name == "write_file":
                norm = self.write_markdown(args["path"], args["content"])
                data = {"path": norm, "status": "written"}
            elif tool_name == "summarize_dir":
                dir_clean = args["dir_path"].strip("/")
                rel = f"{dir_clean}/README.md" if dir_clean else "README.md"
                norm = self.write_markdown(rel, args["readme_content"])
                data = {"path": norm, "status": "summarized"}
            elif tool_name == "search_files":
                fts_q = _sanitize_fts_query(args["query"])
                limit = int(args.get("limit", 10))
                prefix = (args.get("path_prefix") or "").strip("/")
                hits: list[dict[str, Any]] = []
                if fts_q is not None:
                    rows = self._fts.execute(
                        """
                        SELECT rel_path, bm25(fts_files) AS rank_score,
                               snippet(fts_files, 1, '[', ']', '...', 18) AS preview
                          FROM fts_files
                         WHERE fts_files MATCH ?
                         ORDER BY rank_score ASC
                         LIMIT ?
                        """,
                        (fts_q, limit * 3),
                    ).fetchall()
                    for r in rows:
                        rp = r["rel_path"]
                        if prefix and not rp.startswith(prefix):
                            continue
                        hits.append(
                            {
                                "path": rp,
                                "score": round(float(-r["rank_score"]), 4),
                                "preview": r["preview"],
                            }
                        )
                        if len(hits) >= limit:
                            break
                data = {"hits": hits}
            else:
                raise MemCanvasError(f"Unknown tool '{tool_name}'")

            cost = estimate_tokens(json.dumps(data, ensure_ascii=False))
            return ToolResult(ok=True, data=data, token_cost=cost, trace_id=trace_id)
        except Exception as exc:
            err = (
                exc.to_dict()
                if isinstance(exc, MemCanvasError)
                else {
                    "code": "TOOL_EXECUTION_ERROR",
                    "message": str(exc),
                    "details": {},
                }
            )
            return ToolResult(
                ok=False,
                error=err,
                token_cost=estimate_tokens(json.dumps(err, ensure_ascii=False)),
                trace_id=trace_id,
            )

    def _resolve_safe(self, rel_path: str) -> Path:
        candidate = (self.root_dir / rel_path.lstrip("/")).resolve()
        if candidate != self.root_dir and self.root_dir not in candidate.parents:
            raise MemCanvasError(f"Path escapes workspace root: {rel_path}")
        return candidate
