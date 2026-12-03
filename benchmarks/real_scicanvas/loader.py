"""Materialize and verify the RealSciCanvas PDF corpus and its SQLite citation anchors."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from memcanvas.domain.models import DocChunk, Document
from memcanvas.storage.sqlite_store import SQLiteStore
from memcanvas_server.ingestion import ingest_arxiv
from pypdf import PdfReader
from pypdf.errors import PyPdfError

MANIFEST = Path(__file__).with_name("papers.tsv")
CATEGORIES = frozenset({"agent_memory", "rag", "long_context", "multi_agent", "evaluation"})
ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}")
SOURCE_REF = re.compile(r"arxiv_\d{4}_\d{4,5}#p([1-9]\d*)_c[1-9]\d*")
_WATERMARK = re.compile(r"arXiv\s*:\s*(\d{4}\.\d{4,5})(v\d+)?(?!\d)", re.IGNORECASE)


@dataclass(frozen=True)
class Paper:
    arxiv_id: str
    category: str
    title: str
    authors: tuple[str, ...]

    @property
    def doc_id(self) -> str:
        return "arxiv_" + self.arxiv_id.replace(".", "_")


@dataclass(frozen=True)
class Corpus:
    papers: tuple[Paper, ...]
    documents: dict[str, Document]
    chunks: dict[str, DocChunk]

    @property
    def coverage(self) -> dict[str, int]:
        counts = Counter(paper.category for paper in self.papers)
        return {category: counts[category] for category in sorted(CATEGORIES)}

    def require_full_coverage(self) -> None:
        if not 40 <= len(self.papers) <= 50 or any(n == 0 for n in self.coverage.values()):
            raise ValueError(
                f"Need 40–50 verified PDFs across all five domains. "
                f"Found {len(self.papers)}: {self.coverage}."
            )


def load_manifest(path: Path = MANIFEST) -> tuple[Paper, ...]:
    with path.open(encoding="utf-8", newline="") as stream:
        papers = tuple(
            Paper(
                row["arxiv_id"], row["category"], row["title"],
                tuple(name.strip() for name in row["authors"].split(";")),
            )
            for row in csv.DictReader(stream, delimiter="\t")
        )
    if len({paper.arxiv_id for paper in papers}) != len(papers):
        raise ValueError("Duplicate arXiv IDs in the paper manifest.")
    for paper in papers:
        if (
            not ARXIV_ID.fullmatch(paper.arxiv_id) or paper.category not in CATEGORIES
            or not paper.title.strip() or not all(paper.authors)
        ):
            raise ValueError(f"Invalid paper manifest entry: {paper.arxiv_id}.")
    return papers


def _compact_parts(value: str) -> tuple[str, list[int]]:
    chars, positions = [], []
    for index, char in enumerate(value):
        for folded in unicodedata.normalize("NFKD", char).casefold():
            if folded.isalnum() and unicodedata.category(folded) != "Lm":
                chars.append(folded)
                positions.append(index)
    return "".join(chars), positions


def _extract_span(page: str, expected: str) -> tuple[str, int]:
    text, offsets = _compact_parts(page)
    wanted, _ = _compact_parts(expected)
    start = text.find(wanted)
    if not wanted or start < 0:
        raise ValueError(f"Page 1 does not contain {expected!r}.")
    lo, hi = offsets[start], offsets[start + len(wanted) - 1] + 1
    raw_span = page[lo:hi]
    # Keep punctuation and distinguish printed name tokens from typographical line wraps.
    span = " ".join(raw_span.split())
    if expected.startswith("∞") and page[lo - 1:lo] == "∞":
        span = "∞" + span
    return span, hi


def verify_pdf(paper: Paper, payload: bytes) -> tuple[str, list[str], dict[str, str]]:
    """Require PDF bytes, the arXiv watermark, and the curated title/byline on page 1."""
    if not payload.startswith(b"%PDF-"):
        raise ValueError("Response does not contain a PDF.")
    reader = PdfReader(io.BytesIO(payload))
    if not reader.pages:
        raise ValueError("PDF has no pages.")
    page = reader.pages[0].extract_text() or ""
    watermark = _WATERMARK.search(page)
    if watermark is None or watermark[1] != paper.arxiv_id:
        raise ValueError(f"Page 1 does not identify arXiv:{paper.arxiv_id}.")
    title, title_end = _extract_span(page, paper.title)
    # Restrict author checks to the title/byline block. This also blocks a name from a
    # first-page bibliography, footnote, or introduction from validating a wrong byline.
    after_title = page[title_end:title_end + 4000]
    byline = re.split(r"\babstract\b", after_title, maxsplit=1, flags=re.IGNORECASE)[0]
    authors = [_extract_span(byline, name)[0] for name in paper.authors]
    return title, authors, {
        "arxiv_id": paper.arxiv_id,
        "arxiv_version": watermark[1] + (watermark[2] or ""),
        "category": paper.category,
        "pdf_sha256": hashlib.sha256(payload).hexdigest(),
        "identity_source": "page_1",
    }


def ingest_corpus(
    store: SQLiteStore,
    workspace: Path,
    papers: Sequence[Paper],
    *,
    local_pdfs: Sequence[Path] = (),
    download: bool = True,
    timeout: float = 30.0,
) -> dict[str, str]:
    """Resume from verified bytes, or fetch missing PDFs using strict arXiv ingestion."""
    corpus_dir = workspace / "corpus"
    indexed = {doc.id: doc for doc in store.list_documents()}
    failures = {}
    for paper in papers:
        filename = f"{paper.doc_id}.pdf"
        errors = []
        for directory in (corpus_dir, *local_pdfs):
            path = directory / filename
            if not path.is_file():
                continue
            try:
                payload = path.read_bytes()
                title, authors, metadata = verify_pdf(paper, payload)
                existing = indexed.get(paper.doc_id)
                if (
                    directory == corpus_dir and existing
                    and existing.title == title and existing.authors == authors
                    and existing.metadata == metadata and existing.source_type == "arxiv"
                    and existing.source_uri == f"https://arxiv.org/abs/{paper.arxiv_id}"
                    and any(c.page_no == 1 for c in store.list_doc_chunks(paper.doc_id))
                ):
                    break
                ingest_arxiv(
                    store, corpus_dir, paper.arxiv_id,
                    verify_pdf=partial(verify_pdf, paper), pdf_bytes=payload,
                )
                break
            except (OSError, ValueError, PyPdfError) as exc:
                errors.append(f"{path.name}: {exc}")
        else:
            if download:
                try:
                    ingest_arxiv(
                        store, corpus_dir, paper.arxiv_id, timeout_seconds=timeout,
                        verify_pdf=partial(verify_pdf, paper),
                    )
                    continue
                except (OSError, ValueError, PyPdfError) as exc:
                    errors.append(f"{type(exc).__name__}: {exc}")
            failures[paper.arxiv_id] = " | ".join(errors) or "Local PDF unavailable."
    return failures


def load_corpus(
    store: SQLiteStore, workspace: Path, papers: Sequence[Paper], *, strict: bool = True
) -> Corpus:
    """Read real SQLite chunks for every locally verified paper. Reject stale PDF/DB pairs."""
    documents = {doc.id: doc for doc in store.list_documents()}
    verified_papers, verified_documents, chunks = [], {}, {}
    for paper in papers:
        doc = documents.get(paper.doc_id)
        expected_path = f"corpus/{paper.doc_id}.pdf"
        if (
            doc is None or doc.source_type != "arxiv" or doc.file_path != expected_path
            or doc.source_uri != f"https://arxiv.org/abs/{paper.arxiv_id}"
        ):
            continue
        try:
            title, authors, metadata = verify_pdf(paper, (workspace / expected_path).read_bytes())
        except (OSError, ValueError, PyPdfError):
            continue
        if (doc.title, doc.authors, doc.metadata) != (title, authors, metadata):
            continue
        doc_chunks = store.list_doc_chunks(doc.id)
        if not doc_chunks or not any(chunk.page_no == 1 for chunk in doc_chunks):
            raise ValueError(f"Missing page-1 doc_chunks for {doc.id}.")
        for chunk in doc_chunks:
            match = SOURCE_REF.fullmatch(chunk.source_ref)
            if (
                not match or int(match[1]) != chunk.page_no or chunk.page_no > doc.page_count
                or not chunk.text.strip() or chunk.source_ref in chunks
            ):
                raise ValueError(f"Invalid citation anchor: {chunk.source_ref}.")
            chunks[chunk.source_ref] = chunk
        verified_papers.append(paper)
        verified_documents[doc.id] = doc
    corpus = Corpus(tuple(verified_papers), verified_documents, chunks)
    if strict:
        corpus.require_full_coverage()
    return corpus
