"""Standalone Desktop/Web acquisition & artifact mounting toolset (not exposed in lean MCP)."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import (
    default_allowed_code_roots,
    hydrate_code_ref_attachment,
)
from memcanvas.engine.repo_sync import analyze_canvas_drift
from memcanvas.runtime.protocol import ToolSpec
from memcanvas.runtime.toolsets import RegisteredTool

from memcanvas_server.ingestion import ingest_arxiv, ingest_webpage, search_arxiv_papers
from memcanvas_server.memory import append_workspace_memory

if TYPE_CHECKING:
    from memcanvas_server.state import ServerState

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_GH_TOKEN_LOCK = threading.Lock()
_GH_TOKEN_CACHE: tuple[bool, str | None] = (False, None)
_GH_SEARCH_CACHE_LOCK = threading.Lock()
_GH_SEARCH_CACHE: dict[tuple[str, int], tuple[float, list[dict[str, Any]]]] = {}
_GH_CACHE_TTL_SECONDS = 300.0
_GH_QUALIFIER_RE = re.compile(r'(?:^|\s)(?:org|user|repo|language|topic|in|stars|forks|is):|"')
_GH_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "app",
        "architecture",
        "backend",
        "best",
        "cross",
        "design",
        "example",
        "examples",
        "for",
        "framework",
        "guide",
        "in",
        "library",
        "low",
        "of",
        "on",
        "open",
        "opensource",
        "pipeline",
        "platform",
        "practice",
        "practices",
        "reference",
        "service",
        "source",
        "spec",
        "system",
        "the",
        "tutorial",
        "with",
    }
)


class GitHubRateLimitError(RuntimeError):
    """Raised when GitHub's search API returns HTTP 403/429 rate-limit exhaustion."""

    def __init__(self, message: str, *, retry_after_seconds: int | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _clear_github_search_caches() -> None:
    """Reset in-memory GitHub search & token caches (primarily for deterministic tests)."""
    global _GH_TOKEN_CACHE
    with _GH_SEARCH_CACHE_LOCK:
        _GH_SEARCH_CACHE.clear()
    with _GH_TOKEN_LOCK:
        _GH_TOKEN_CACHE = (False, None)


def _resolve_github_token() -> str | None:
    """Resolve optional GitHub token from env vars or local `gh` CLI (30 vs 10 req/min)."""
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val

    global _GH_TOKEN_CACHE
    with _GH_TOKEN_LOCK:
        resolved, cached = _GH_TOKEN_CACHE
        if resolved:
            return cached

    token: str | None = None
    gh_candidates = [
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
    ]
    gh_bin = next((c for c in gh_candidates if c and Path(c).is_file()), None)
    if gh_bin:
        try:
            proc = subprocess.run(
                [gh_bin, "auth", "token"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            candidate = (proc.stdout or "").strip()
            if proc.returncode == 0 and candidate:
                token = candidate
        except Exception:
            token = None

    with _GH_TOKEN_LOCK:
        _GH_TOKEN_CACHE = (True, token)
    return token


def _relax_github_query(query: str) -> str | None:
    """Condense a verbose natural-language query into 2-3 high-signal GitHub search keywords."""
    cleaned = query.strip()
    if not cleaned or _GH_QUALIFIER_RE.search(cleaned):
        return None
    raw_tokens = re.findall(r"[A-Za-z0-9_./+-]+", cleaned)
    if len(raw_tokens) <= 2:
        return None
    core: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        low = tok.lower()
        if low in _GH_STOPWORDS or low in seen or len(low) <= 1:
            continue
        seen.add(low)
        core.append(tok)
    candidates = core[:3] if core else raw_tokens[:2]
    relaxed = " ".join(candidates).strip()
    if not relaxed or relaxed.lower() == cleaned.lower():
        return None
    return relaxed


def _parse_retry_after(resp: httpx.Response) -> int | None:
    retry_after = resp.headers.get("Retry-After")
    if retry_after and retry_after.isdigit():
        return max(1, int(retry_after))
    reset = resp.headers.get("X-RateLimit-Reset")
    if reset and reset.isdigit():
        delta = int(reset) - int(time.time())
        return max(1, min(300, delta))
    return None


def _execute_github_search_request(
    query: str,
    *,
    limit: int,
    token: str | None,
) -> list[dict[str, Any]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "MemCanvas-Agent/0.1",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    resp = httpx.get(
        "https://api.github.com/search/repositories",
        params={"q": query, "sort": "stars", "order": "desc", "per_page": limit},
        headers=headers,
        timeout=12.0,
    )

    if resp.status_code == 401 and token:
        # Cached/env token invalid or expired: clear cache and retry unauthenticated once.
        global _GH_TOKEN_CACHE
        with _GH_TOKEN_LOCK:
            _GH_TOKEN_CACHE = (True, None)
        return _execute_github_search_request(query, limit=limit, token=None)

    if resp.status_code in {403, 429}:
        body_lower = (resp.text or "").lower()
        remaining = resp.headers.get("X-RateLimit-Remaining")
        if resp.status_code == 429 or remaining == "0" or "rate limit" in body_lower:
            retry_s = _parse_retry_after(resp)
            wait_hint = f" (~{retry_s}s)" if retry_s else ""
            raise GitHubRateLimitError(
                f"GitHub Search API rate limit exceeded{wait_hint}.",
                retry_after_seconds=retry_s,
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
    """Query GitHub public repository search API with auth, caching, and query relaxation."""
    normalized = " ".join((query or "").split())
    if not normalized:
        return []
    limit = max(1, min(10, int(max_results)))
    cache_key = (normalized.lower(), limit)
    now = time.monotonic()

    with _GH_SEARCH_CACHE_LOCK:
        cached = _GH_SEARCH_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < _GH_CACHE_TTL_SECONDS:
            return list(cached[1])

    token = _resolve_github_token()
    try:
        repos = _execute_github_search_request(normalized, limit=limit, token=token)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 422:
            relaxed_on_err = _relax_github_query(normalized)
            if not relaxed_on_err:
                return []
            repos = _execute_github_search_request(relaxed_on_err, limit=limit, token=token)
        else:
            raise

    if not repos:
        relaxed = _relax_github_query(normalized)
        if relaxed:
            try:
                repos = _execute_github_search_request(relaxed, limit=limit, token=token)
            except GitHubRateLimitError:
                repos = []

    with _GH_SEARCH_CACHE_LOCK:
        _GH_SEARCH_CACHE[cache_key] = (time.monotonic(), list(repos))
    return repos


def build_desktop_acquisition_tools(
    state: ServerState,
    *,
    workspace: Any | None = None,
    workspace_dir: Path | None = None,
) -> list[RegisteredTool]:
    """Provide self-contained source acquisition & artifact mounting tools for standalone app."""
    bound_ws = workspace if workspace is not None else state.workspace
    bound_dir = workspace_dir if workspace_dir is not None else state.workspace_dir

    def _search_corpus(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args["query"])
        limit = max(1, min(15, int(args.get("limit", 8))))
        hits = bound_ws.store.search_doc_chunks(query, limit=limit)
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
        query = str(args.get("query") or "").strip()
        try:
            max_results = int(args.get("max_results", 5))
        except (TypeError, ValueError):
            max_results = 5
        try:
            repos = search_github_repositories(query, max_results=max_results)
        except GitHubRateLimitError as exc:
            return {
                "repositories": [],
                "rate_limited": True,
                "retry_after_seconds": exc.retry_after_seconds,
                "hint": (
                    "GitHub Search API rate limit reached. Stop calling search_github in this "
                    "run and proceed using existing references/knowledge (configure GITHUB_TOKEN "
                    "or `gh auth login` for higher quota)."
                ),
            }
        except httpx.HTTPError as exc:
            return {
                "repositories": [],
                "network_error": str(exc),
                "hint": (
                    "GitHub search failed due to a network/HTTP error; "
                    "proceed with available context."
                ),
            }
        return {"repositories": repos}

    def _search_arxiv(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        papers = search_arxiv_papers(
            str(args["query"]),
            max_results=int(args.get("max_results", 5)),
        )
        return {"papers": papers}

    def _ingest_arxiv(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        corpus_dir = bound_dir / "corpus"
        doc, chunks = ingest_arxiv(bound_ws.store, corpus_dir, str(args["arxiv_id"]))
        return {
            "doc_id": doc.id,
            "title": doc.title,
            "authors": doc.authors[:5],
            "chunk_count": len(chunks),
            "sample_source_refs": [c.source_ref for c in chunks[:5]],
        }

    def _fetch_webpage(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        corpus_dir = bound_dir / "corpus"
        doc, chunks = ingest_webpage(
            bound_ws.store,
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
            artifacts_dir = bound_dir / "artifacts"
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
        att = hydrate_code_ref_attachment(
            att,
            base_dir=bound_dir,
            allowed_roots=default_allowed_code_roots(bound_dir),
        )

        cvs = bound_ws.canvas.get_canvas(agent_id, canvas_id)
        node, new_rev = bound_ws.canvas.add_node_attachment(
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

    def _remember_preference(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        category = str(args.get("category") or "Preference")
        note = str(args["note"])
        added, path = append_workspace_memory(
            bound_dir,
            category=category,
            note=note,
        )
        return {
            "saved": added,
            "path": path.name,
            "category": category,
            "note": note,
        }

    def _sync_drift(agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        return analyze_canvas_drift(bound_ws, bound_dir, agent_id, str(args["canvas_id"]))

    def _ask_user_fallback(_agent_id: str, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "answers": [],
            "skipped": True,
            "questions": args.get("questions") or [],
            "hint": "Interactive UI unavailable; proceed with your recommended option.",
        }

    return [
        RegisteredTool(
            spec=ToolSpec(
                name="sync_drift",
                description=(
                    "Inspect mounted source fingerprints, downstream impact, Git diff stats, "
                    "and changed source files that are not yet mounted on the canvas."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {"canvas_id": {"type": "string"}},
                    "required": ["canvas_id"],
                },
            ),
            handler=_sync_drift,
            mutating=False,
            category="canvas",
        ),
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
                    "Search public GitHub open-source repositories by concise keywords (2-4 core "
                    "terms; GitHub uses strict AND, so avoid long sentences). Keep to 1-3 targeted "
                    "calls per task to discover proven reference architectures, SDKs, or baselines."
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
        RegisteredTool(
            spec=ToolSpec(
                name="remember_preference",
                description=(
                    "Save a durable cross-canvas user preference, tech-stack decision, or "
                    "engineering redline to workspace MEMORY.md so future canvases remember it."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "description": "e.g. TechStack, Architecture, CodingStyle, Redline",
                        },
                        "note": {"type": "string"},
                    },
                    "required": ["note"],
                },
            ),
            handler=_remember_preference,
            mutating=True,
            category="memory",
        ),
        RegisteredTool(
            spec=ToolSpec(
                name="ask_user",
                description=(
                    "Present 1-3 interactive multiple-choice option cards to the user when "
                    "requirements, tech stack, platform priorities, or architecture decisions "
                    "are ambiguous. Put your recommended choice first; prefer this over asking "
                    "plain-text questions."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "questions": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 3,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "question": {"type": "string"},
                                    "multi_select": {"type": "boolean", "default": False},
                                    "options": {
                                        "type": "array",
                                        "minItems": 2,
                                        "maxItems": 5,
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "label": {"type": "string"},
                                                "description": {"type": "string"},
                                                "recommended": {"type": "boolean"},
                                            },
                                            "required": ["label"],
                                        },
                                    },
                                },
                                "required": ["question", "options"],
                            },
                        }
                    },
                    "required": ["questions"],
                },
            ),
            handler=_ask_user_fallback,
            mutating=False,
            category="interaction",
        ),
    ]
