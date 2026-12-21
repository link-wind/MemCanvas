"""Local literature ingestion pipeline: PDF (pypdf), Markdown/Text, and arXiv ID fetcher."""

from __future__ import annotations

import http.client
import io
import ipaddress
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from memcanvas.domain.models import DocChunk, Document
from memcanvas.engine.composition import estimate_tokens
from memcanvas.storage.sqlite_store import SQLiteStore

_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5}(?:v\d+)?)")
_HEADING_RE = re.compile(r"^(?:#{1,4}\s+|(?:\d+(?:\.\d+)*)\s+[A-Z\u4e00-\u9fff])")
_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _slug_doc_id(prefix: str, raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw.strip()).strip("_.")
    if not cleaned:
        cleaned = uuid.uuid4().hex[:8]
    return f"{prefix}_{cleaned[:40]}"


def _split_paragraphs_into_chunks(
    text: str,
    *,
    doc_id: str,
    page_no: int,
    default_section: str = "",
    max_chars: int = 1200,
) -> list[DocChunk]:
    lines = text.splitlines()
    chunks: list[DocChunk] = []
    current_section = default_section
    buf: list[str] = []
    buf_len = 0
    chunk_idx = 0

    def _flush() -> None:
        nonlocal buf, buf_len, chunk_idx
        body = "\n".join(buf).strip()
        if not body:
            buf = []
            buf_len = 0
            return
        chunk_idx += 1
        cid = f"p{page_no}_c{chunk_idx}"
        chunks.append(
            DocChunk(
                doc_id=doc_id,
                chunk_id=cid,
                page_no=page_no,
                section=current_section or f"Page {page_no}",
                text=body,
                token_count=estimate_tokens(body),
            )
        )
        buf = []
        buf_len = 0

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if buf_len >= max_chars // 2:
                _flush()
            continue
        if _HEADING_RE.match(stripped) and len(stripped) < 120:
            if buf:
                _flush()
            current_section = stripped.lstrip("#").strip()
            buf.append(stripped)
            buf_len += len(stripped)
            continue
        if buf_len + len(stripped) > max_chars and buf:
            _flush()
        buf.append(stripped)
        buf_len += len(stripped) + 1

    _flush()
    return chunks


def _safe_corpus_filename(filename: str | None, fallback: str) -> str:
    """Restrict corpus filenames to a single sanitized basename inside corpus/."""
    if not filename:
        return fallback
    leaf = Path(filename.replace("\\", "/")).name
    if not leaf or leaf in {".", ".."}:
        return fallback
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", leaf).strip("._")
    if not cleaned:
        return fallback
    return cleaned[:120]


def ingest_markdown_text(
    store: SQLiteStore,
    corpus_dir: Path,
    *,
    title: str,
    text: str,
    doc_id: str | None = None,
    authors: list[str] | None = None,
    source_type: str = "markdown",
    source_uri: str = "",
    filename: str | None = None,
) -> tuple[Document, list[DocChunk]]:
    """Save Markdown/plain text into corpus/ and index section chunks into SQLite FTS5."""
    corpus_dir.mkdir(parents=True, exist_ok=True)
    corpus_root = corpus_dir.resolve()
    did = doc_id or _slug_doc_id("doc", title)
    fname = _safe_corpus_filename(filename, f"{did}.md")
    out_file = (corpus_root / fname).resolve()
    if not out_file.is_relative_to(corpus_root):
        raise ValueError(f"Unsafe corpus filename rejected: {filename!r}")
    out_file.write_text(text, encoding="utf-8")

    chunks = _split_paragraphs_into_chunks(text, doc_id=did, page_no=1, default_section="Overview")
    doc = Document(
        id=did,
        title=title,
        authors=authors or [],
        source_type="text" if source_type == "text" else "markdown",
        source_uri=source_uri,
        file_path=str(out_file.relative_to(corpus_root.parent)),
        page_count=1,
    )
    store.save_document(doc, chunks)
    return doc, chunks


def ingest_pdf_bytes(
    store: SQLiteStore,
    corpus_dir: Path,
    *,
    filename: str,
    raw_bytes: bytes,
    doc_id: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    source_type: str = "pdf",
    source_uri: str = "",
    metadata: dict | None = None,
) -> tuple[Document, list[DocChunk]]:
    """Persist PDF bytes into corpus/, extract page text via pypdf, and index chunks."""
    # Only PDF ingestion needs the parser. Keep it off the server startup path.
    from pypdf import PdfReader

    corpus_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(filename).stem
    did = doc_id or _slug_doc_id("pdf", stem)
    safe_name = f"{did}.pdf"
    out_file = corpus_dir / safe_name
    reader = PdfReader(io.BytesIO(raw_bytes))
    pdf_meta = reader.metadata
    resolved_title = title or (str(pdf_meta.title).strip() if pdf_meta and pdf_meta.title else stem)
    resolved_authors = list(authors or [])
    if not resolved_authors and pdf_meta and pdf_meta.author:
        resolved_authors = [str(pdf_meta.author).strip()]

    all_chunks: list[DocChunk] = []
    for page_idx, page in enumerate(reader.pages, start=1):
        extracted = page.extract_text() or ""
        if not extracted.strip():
            continue
        all_chunks.extend(
            _split_paragraphs_into_chunks(
                extracted,
                doc_id=did,
                page_no=page_idx,
                default_section=f"Page {page_idx}",
            )
        )

    if not all_chunks:
        all_chunks.append(
            DocChunk(
                doc_id=did,
                chunk_id="p1_c1",
                page_no=1,
                section="Page 1",
                text="(No extractable text layer found in PDF; image-only PDF requires OCR.)",
                token_count=14,
            )
        )

    doc = Document(
        id=did,
        title=resolved_title,
        authors=resolved_authors,
        source_type="arxiv" if source_type == "arxiv" else "pdf",
        source_uri=source_uri,
        file_path=str(out_file.relative_to(corpus_dir.parent)),
        page_count=len(reader.pages),
        metadata=metadata or {},
    )
    out_file.write_bytes(raw_bytes)
    store.save_document(doc, all_chunks)
    return doc, all_chunks


def normalize_arxiv_id(raw: str) -> str:
    match = _ARXIV_ID_RE.search(raw.strip())
    if not match:
        raise ValueError(f"无法解析 arXiv 编号 '{raw}'，请提供形如 '2502.12110' 或完整 arXiv 链接")
    return match.group(1)


def _fetch_url_bytes(
    req: urllib.request.Request,
    *,
    timeout_seconds: float,
    attempts: int = 3,
) -> bytes:
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as res:
                return res.read()
        except (
            http.client.IncompleteRead,
            http.client.HTTPException,
            urllib.error.URLError,
            TimeoutError,
            OSError,
        ) as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(1.0 + attempt)
    assert last_exc is not None
    raise last_exc


def ingest_arxiv(
    store: SQLiteStore,
    corpus_dir: Path,
    arxiv_input: str,
    *,
    timeout_seconds: float = 30.0,
    verify_pdf: Callable[[bytes], tuple[str, list[str], dict]] | None = None,
    pdf_bytes: bytes | None = None,
) -> tuple[Document, list[DocChunk]]:
    """Fetch arXiv metadata + PDF (fallback to abstract if PDF fetch fails) and index locally."""
    arxiv_id = normalize_arxiv_id(arxiv_input)
    did = f"arxiv_{arxiv_id.replace('.', '_')}"
    abs_url = f"https://arxiv.org/abs/{arxiv_id}"

    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    req_pdf = urllib.request.Request(pdf_url, headers={"User-Agent": "MemCanvas/0.1"})
    if verify_pdf is not None:
        if pdf_bytes is None:
            pdf_bytes = _fetch_url_bytes(req_pdf, timeout_seconds=timeout_seconds)
        verified_title, verified_authors, metadata = verify_pdf(pdf_bytes)
        return ingest_pdf_bytes(
            store, corpus_dir, filename=f"{did}.pdf", raw_bytes=pdf_bytes,
            doc_id=did, title=verified_title, authors=verified_authors,
            source_type="arxiv", source_uri=abs_url, metadata=metadata,
        )
    if pdf_bytes is not None:
        raise ValueError("Pre-fetched arXiv PDF bytes require a PDF verifier.")

    # 1. Fetch Atom metadata (title, authors, summary)
    title = f"arXiv:{arxiv_id}"
    authors: list[str] = []
    summary = ""
    api_url = f"https://export.arxiv.org/api/query?id_list={arxiv_id}"
    req_meta = urllib.request.Request(api_url, headers={"User-Agent": "MemCanvas/0.1"})
    try:
        with urllib.request.urlopen(req_meta, timeout=timeout_seconds) as res:
            root = ET.fromstring(res.read())
        entry = root.find("atom:entry", _ATOM_NS)
        if entry is not None:
            t_el = entry.find("atom:title", _ATOM_NS)
            if t_el is not None and t_el.text:
                title = " ".join(t_el.text.split())
            s_el = entry.find("atom:summary", _ATOM_NS)
            if s_el is not None and s_el.text:
                summary = " ".join(s_el.text.split())
            for auth_el in entry.findall("atom:author", _ATOM_NS):
                name_el = auth_el.find("atom:name", _ATOM_NS)
                if name_el is not None and name_el.text:
                    authors.append(name_el.text.strip())
    except Exception:
        pass

    # 2. Download PDF and extract full text chunks
    try:
        with urllib.request.urlopen(req_pdf, timeout=timeout_seconds) as res:
            pdf_bytes = res.read()
        if pdf_bytes.startswith(b"%PDF"):
            resolved_meta_title = title if title != f"arXiv:{arxiv_id}" else None
            return ingest_pdf_bytes(
                store,
                corpus_dir,
                filename=f"arXiv:{arxiv_id}.pdf",
                raw_bytes=pdf_bytes,
                doc_id=did,
                title=resolved_meta_title,
                authors=authors,
                source_type="arxiv",
                source_uri=abs_url,
            )
    except urllib.error.URLError:
        pass

    if not summary:
        raise RuntimeError(f"无法拉取 arXiv:{arxiv_id} 的 PDF 或摘要，请检查网络连接")

    md_text = (
        f"# {title}\n\nAuthors: {', '.join(authors)}\nSource: {abs_url}\n\n## Abstract\n{summary}\n"
    )
    return ingest_markdown_text(
        store,
        corpus_dir,
        title=title,
        text=md_text,
        doc_id=did,
        authors=authors,
        source_type="markdown",
        source_uri=abs_url,
        filename=f"{did}.md",
    )


def search_arxiv_papers(
    query: str,
    *,
    max_results: int = 5,
    timeout_seconds: float = 15.0,
) -> list[dict[str, Any]]:
    """Query the public arXiv Atom API and return structured paper metadata."""
    cleaned = query.strip()
    if not cleaned:
        return []
    limit = max(1, min(12, max_results))
    encoded = urllib.parse.quote(cleaned)
    url = (
        f"https://export.arxiv.org/api/query?search_query=all:{encoded}"
        f"&start=0&max_results={limit}&sortBy=relevance&sortOrder=descending"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "MemCanvas/0.1"})
    with urllib.request.urlopen(req, timeout=timeout_seconds) as res:
        root = ET.fromstring(res.read())

    results: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", _ATOM_NS):
        id_el = entry.find("atom:id", _ATOM_NS)
        raw_id = id_el.text.strip() if id_el is not None and id_el.text else ""
        match = _ARXIV_ID_RE.search(raw_id)
        arxiv_id = match.group(1) if match else raw_id
        t_el = entry.find("atom:title", _ATOM_NS)
        s_el = entry.find("atom:summary", _ATOM_NS)
        pub_el = entry.find("atom:published", _ATOM_NS)
        authors = [
            el.text.strip()
            for el in entry.findall("atom:author/atom:name", _ATOM_NS)
            if el.text
        ]
        results.append(
            {
                "arxiv_id": arxiv_id,
                "title": " ".join((t_el.text or "").split()) if t_el is not None else "",
                "authors": authors[:5],
                "published": (pub_el.text or "")[:10] if pub_el is not None else "",
                "summary": " ".join((s_el.text or "").split())[:500] if s_el is not None else "",
                "url": raw_id,
            }
        )
    return results


class _MarkdownHTMLParser(HTMLParser):
    """Minimal stdlib HTML-to-Markdown extractor stripping scripts, styles, and nav chrome."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "aside"})
    _HEADING_TAGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### "}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.page_title = ""
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        _ = attrs
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
        elif t in self._HEADING_TAGS:
            self._parts.append(f"\n\n{self._HEADING_TAGS[t]}")
        elif t in {"p", "div", "section", "article", "br"}:
            self._parts.append("\n")
        elif t == "li":
            self._parts.append("\n- ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t == "title":
            self._in_title = False
        elif t in {"p", "h1", "h2", "h3", "h4", "li"} and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        text = " ".join(data.split())
        if not text:
            return
        if self._in_title and not self.page_title:
            self.page_title = text
            return
        self._parts.append(text + " ")

    def to_markdown(self) -> str:
        raw = "".join(self._parts)
        lines = [line.strip() for line in raw.splitlines()]
        compact = "\n".join(line for line in lines if line)
        return compact.strip()


def _validate_public_http_url(url: str) -> urllib.parse.ParseResult:
    """Reject non-HTTP(S) schemes and localhost/private IP targets (SSRF protection)."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Unsupported URL (must be public http/https): {url}")
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        raise ValueError(f"Blocked local/loopback URL for security: {url}")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except OSError as exc:
        raise ValueError(f"Cannot resolve host '{host}': {exc}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError(f"Blocked non-public IP target '{ip}' for URL: {url}")
    return parsed


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-validate every HTTP redirect hop against public-IP SSRF rules."""

    max_redirections = 5

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        _validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def html_to_markdown(html: str) -> tuple[str, str]:
    """Convert raw HTML into (page_title, clean_markdown)."""
    parser = _MarkdownHTMLParser()
    parser.feed(html)
    return parser.page_title.strip(), parser.to_markdown()


def ingest_webpage(
    store: SQLiteStore,
    corpus_dir: Path,
    url: str,
    *,
    title: str | None = None,
    raw_html: str | None = None,
    timeout_seconds: float = 15.0,
    max_bytes: int = 512_000,
) -> tuple[Document, list[DocChunk]]:
    """Fetch a public webpage (SSRF-checked), extract Markdown, and index provenance chunks."""
    parsed = urllib.parse.urlparse(url.strip())
    if raw_html is None:
        parsed = _validate_public_http_url(url)
        req = urllib.request.Request(
            url.strip(),
            headers={"User-Agent": "MemCanvas/0.1 (+https://github.com/memcanvas)"},
        )
        opener = urllib.request.build_opener(_SafeRedirectHandler())
        with opener.open(req, timeout=timeout_seconds) as res:
            body_bytes = res.read(max_bytes + 1)[:max_bytes]
            content_type = res.headers.get("Content-Type", "")
        decoded = body_bytes.decode("utf-8", errors="replace")
        if "html" in content_type.lower() or "<html" in decoded[:400].lower():
            extracted_title, md_body = html_to_markdown(decoded)
        else:
            extracted_title, md_body = "", decoded.strip()
    else:
        extracted_title, md_body = html_to_markdown(raw_html)

    if not md_body:
        raise RuntimeError(f"No readable text extracted from URL: {url}")

    final_title = (title or extracted_title or parsed.netloc or "Web Document").strip()
    slug_src = f"{parsed.netloc}_{parsed.path}".strip("_") or final_title
    doc_id = _slug_doc_id("web", slug_src)
    full_md = f"# {final_title}\n\nSource: {url.strip()}\n\n{md_body}\n"
    return ingest_markdown_text(
        store,
        corpus_dir,
        title=final_title,
        text=full_md,
        doc_id=doc_id,
        source_type="markdown",
        source_uri=url.strip(),
        filename=f"{doc_id}.md",
    )
