"""Standalone Desktop/Web acquisition & artifact mounting toolset (not exposed in lean MCP)."""

from __future__ import annotations

import hashlib
import mimetypes
import re
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import hydrate_code_ref_attachment
from memcanvas.runtime.protocol import ToolSpec
from memcanvas.runtime.toolsets import RegisteredTool

from memcanvas_server.ingestion import ingest_arxiv, ingest_webpage, search_arxiv_papers

if TYPE_CHECKING:
    from memcanvas_server.state import ServerState

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_artifact_filename(raw_name: str, default_ext: str = ".txt") -> str:
    """Produce a safe single-segment filename inside workspace/artifacts/."""
    base = Path(raw_name or f"artifact{default_ext}").name
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = f"artifact_{uuid.uuid4().hex[:6]}{default_ext}"
    if "." not in cleaned and default_ext:
        cleaned = f"{cleaned}{default_ext}"
    return cleaned


def search_github_repositories(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    """Query GitHub public repository search API for open-source engineering & research refs."""
    limit = max(1, min(10, int(max_results)))
    resp = httpx.get(
        "https://api.github.com/search/repositories",
        params={"q": query, "sort": "stars", "order": "desc", "per_page": limit},
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "MemCanvas-Agent/0.1",
        },
        timeout=12.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    items = payload.get("items") or []
    return [
        {
            "full_name": str(item.get("full_name", "")),
            "url": str(item.get("html_url", "")),
            "description": str(item.get("description") or "")[:280],
            "stars": int(item.get("stargazers_count") or 0),
            "language": item.get("language") or "",
            "topics": list(item.get("topics") or [])[:6],
        }
        for item in items[:limit]
    ]


def build_desktop_acquisition_tools(state: ServerState) -> list[RegisteredTool]:
    """Provide self-contained source acquisition & artifact mounting tools for standalone app."""

    def _search_corpus(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args["query"])
        limit = max(1, min(15, int(args.get("limit", 8))))
        hits = state.workspace.store.search_doc_chunks(query, limit=limit)
        return {
            "hits": [
                {
                    "source_ref": chunk.source_ref,
                    "doc_id": doc.id,
                    "doc_title": doc.title,
                    "page_no": chunk.page_no,
                    "section": chunk.section,
                    "excerpt": chunk.text[:480],
                    "score": round(score, 4),
                }
                for doc, chunk, score in hits
            ]
        }

    def _search_github(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        repos = search_github_repositories(
            str(args["query"]),
            max_results=int(args.get("max_results", 5)),
        )
        return {"repositories": repos}

    def _search_arxiv(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        papers = search_arxiv_papers(
            str(args["query"]),
            max_results=int(args.get("max_results", 5)),
        )
        return {"papers": papers}

    def _ingest_arxiv(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        corpus_dir = state.workspace_dir / "corpus"
        doc, chunks = ingest_arxiv(state.workspace.store, corpus_dir, str(args["arxiv_id"]))
        return {
            "doc_id": doc.id,
            "title": doc.title,
            "authors": doc.authors[:5],
            "chunk_count": len(chunks),
            "sample_source_refs": [c.source_ref for c in chunks[:5]],
        }

    def _fetch_webpage(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        corpus_dir = state.workspace_dir / "corpus"
        doc, chunks = ingest_webpage(
            state.workspace.store,
            corpus_dir,
            str(args["url"]),
            title=args.get("title"),
        )
        return {
            "doc_id": doc.id,
            "title": doc.title,
            "source_uri": doc.source_uri,
            "chunk_count": len(chunks),
            "sample_source_refs": [c.source_ref for c in chunks[:5]],
            "preview": chunks[0].text[:420] if chunks else "",
        }

    def _attach_artifact(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        canvas_id = str(args["canvas_id"])
        node_id = str(args["node_id"])
        att_type = str(args["type"])
        title = str(args["title"])
        uri = str(args.get("uri") or "").strip()
        mime_type = args.get("mime_type")
        sha256: str | None = args.get("sha256")
        excerpt = str(args.get("excerpt") or "")

        content_text = args.get("content_text")
        if content_text is not None:
            artifacts_dir = state.workspace_dir / "artifacts"
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            default_ext = (
                ".html"
                if att_type == "html"
                else ".svg"
                if att_type == "image"
                else ".md"
                if att_type == "doc"
                else ".txt"
            )
            filename = sanitize_artifact_filename(
                str(args.get("filename") or f"{title}{default_ext}"),
                default_ext=default_ext,
            )
            target = artifacts_dir / filename
            if target.exists():
                stem = target.stem
                suffix = target.suffix
                filename = f"{stem}_{uuid.uuid4().hex[:6]}{suffix}"
                target = artifacts_dir / filename
            raw_bytes = str(content_text).encode("utf-8")
            target.write_bytes(raw_bytes)
            uri = f"artifacts/{filename}"
            sha256 = hashlib.sha256(raw_bytes).hexdigest()
            guessed_mime, _ = mimetypes.guess_type(filename)
            mime_type = mime_type or guessed_mime or "text/plain"
            if not excerpt and att_type != "image":
                excerpt = str(content_text)[:320]

        if not uri:
            raise ValueError("Provide either 'uri' or 'content_text' to attach_artifact")

        att = Attachment(
            type=att_type,  # type: ignore[arg-type]
            title=title,
            uri=uri,
            mime_type=mime_type,
            line_start=args.get("line_start"),
            line_end=args.get("line_end"),
            sha256=sha256,
            excerpt=excerpt,
        )
        att = hydrate_code_ref_attachment(att, base_dir=state.workspace_dir)

        ws = state.workspace
        cvs = ws.canvas.get_canvas(agent_id, canvas_id)
        node, new_rev = ws.canvas.add_node_attachment(
            agent_id,
            canvas_id,
            node_id,
            att,
            expected_rev=cvs.working_rev,
        )
        return {
            "canvas_id": canvas_id,
            "node_id": node.id,
            "working_rev": new_rev,
            "attachment": att.model_dump(mode="json"),
        }

    return [
        RegisteredTool(
            spec=ToolSpec(
                name="search_corpus",
                description=(
                    "Search indexed local workspace papers & documents to retrieve grounded "
                    "excerpts with clickable source_ref anchors."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "default": 8},
                    },
                    "required": ["query"],
                },
            ),
            handler=_search_corpus,
            mutating=False,
            category="acquisition",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="search_github",
                description=(
                    "Search public GitHub open-source repositories by keywords to discover "
                    "proven reference architectures, SDKs, or research baselines."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "max_results": {"type": "integer", "default": 5},
                    },
                    "required": ["query"],
                },
            ),
            handler=_search_github,
            mutating=False,
            category="acquisition",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="attach_artifact",
                description=(
                    "Mount a multimodal artifact onto an existing canvas node: write generated "
                    "SVG/HTML UI mockups, diagrams, or specs into workspace/artifacts/ "
                    "(via content_text + filename), bind a local code_ref file (uri + optional "
                    "line_start/line_end for SHA-256 drift detection), or attach a repo/URL."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "canvas_id": {"type": "string"},
                        "node_id": {"type": "string"},
                        "type": {
                            "type": "string",
                            "enum": ["image", "html", "code_ref", "repo", "url", "doc"],
                        },
                        "title": {"type": "string"},
                        "uri": {"type": "string"},
                        "filename": {"type": "string"},
                        "content_text": {"type": "string"},
                        "mime_type": {"type": "string"},
                        "line_start": {"type": "integer"},
                        "line_end": {"type": "integer"},
                        "excerpt": {"type": "string"},
                    },
                    "required": ["canvas_id", "node_id", "type", "title"],
                },
            ),
            handler=_attach_artifact,
            mutating=True,
            category="acquisition",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="search_arxiv",
                description=(
                    "Search arXiv for primary research papers by topic or keywords. "
                    "Use ingest_arxiv next to index relevant papers with provenance anchors."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "max_results": {"type": "integer", "default": 5},
                    },
                    "required": ["query"],
                },
            ),
            handler=_search_arxiv,
            mutating=False,
            category="acquisition",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="ingest_arxiv",
                description=(
                    "Download and index an arXiv paper into the local corpus so its sections "
                    "can be searched and cited via verifiable source_ref pointers."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {"arxiv_id": {"type": "string"}},
                    "required": ["arxiv_id"],
                },
            ),
            handler=_ingest_arxiv,
            mutating=True,
            category="acquisition",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="fetch_webpage",
                description=(
                    "Fetch a public technical webpage or documentation URL (SSRF-protected), "
                    "convert it to clean Markdown, and index it into the local corpus with "
                    "verifiable source_ref pointers."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        "title": {"type": "string"},
                    },
                    "required": ["url"],
                },
            ),
            handler=_fetch_webpage,
            mutating=True,
            category="acquisition",
        ),
    ]
