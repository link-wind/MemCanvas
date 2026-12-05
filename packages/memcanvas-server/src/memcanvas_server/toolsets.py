"""Standalone Desktop/Web provenance acquisition toolset (not exposed in lean MCP plugin)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from memcanvas.runtime.protocol import ToolSpec
from memcanvas.runtime.toolsets import RegisteredTool

from memcanvas_server.ingestion import ingest_arxiv, ingest_webpage, search_arxiv_papers

if TYPE_CHECKING:
    from memcanvas_server.state import ServerState


def build_desktop_acquisition_tools(state: ServerState) -> list[RegisteredTool]:
    """Provide self-contained source acquisition tools for the standalone MemCanvas app."""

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

    return [
        RegisteredTool(
            spec=ToolSpec(
                name="search_corpus",
                description=(
                    "Search indexed local workspace papers & documents to retrieve grounded "
                    "excerpts with clickable source_ref anchors for evidence nodes."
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
