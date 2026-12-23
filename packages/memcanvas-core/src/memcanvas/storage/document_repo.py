from __future__ import annotations

import json
import sqlite3
from typing import Any

from memcanvas.domain.errors import NotFoundError
from memcanvas.domain.models import (
    DocChunk,
    Document,
)

from .sqlite_connection import SQLiteConnection
from .sqlite_values import _dt_to_iso, _iso_to_dt, _sanitize_fts_query


class DocumentRepository(SQLiteConnection):
    # ------------------------------------------------------------------
    # Local Literature Corpus (Documents, Chunks, FTS5 Search & Provenance)
    # ------------------------------------------------------------------

    def save_document(self, doc: Document, chunks: list[DocChunk]) -> Document:
        with self.transaction():
            self._conn.execute(
                """
                INSERT INTO documents (
                    id, title, authors_json, source_type, source_uri,
                    file_path, page_count, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    authors_json = excluded.authors_json,
                    source_type = excluded.source_type,
                    source_uri = excluded.source_uri,
                    file_path = excluded.file_path,
                    page_count = excluded.page_count,
                    metadata_json = excluded.metadata_json
                """,
                (
                    doc.id,
                    doc.title,
                    json.dumps(doc.authors, ensure_ascii=False),
                    doc.source_type,
                    doc.source_uri,
                    doc.file_path,
                    doc.page_count,
                    json.dumps(doc.metadata, ensure_ascii=False),
                    _dt_to_iso(doc.created_at),
                ),
            )
            self._conn.execute("DELETE FROM doc_chunks WHERE doc_id = ?", (doc.id,))
            self._conn.execute("DELETE FROM fts_chunks WHERE doc_id = ?", (doc.id,))
            for seq_order, ch in enumerate(chunks):
                self._conn.execute(
                    """
                    INSERT INTO doc_chunks (
                        doc_id, chunk_id, page_no, section, text, token_count, seq_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc.id,
                        ch.chunk_id,
                        ch.page_no,
                        ch.section,
                        ch.text,
                        ch.token_count,
                        seq_order,
                    ),
                )
                self._conn.execute(
                    """
                    INSERT INTO fts_chunks (doc_id, chunk_id, section, text)
                    VALUES (?, ?, ?, ?)
                    """,
                    (doc.id, ch.chunk_id, ch.section, ch.text),
                )
        return doc

    def has_indexed_documents(self) -> bool:
        return self._conn.execute("SELECT 1 FROM doc_chunks LIMIT 1").fetchone() is not None

    def list_documents(self) -> list[Document]:
        rows = self._conn.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
        return [self._row_to_document(r) for r in rows]

    def get_document(self, doc_id: str) -> Document:
        row = self._conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Document '{doc_id}' not found", details={"doc_id": doc_id})
        return self._row_to_document(row)

    def list_doc_chunks(self, doc_id: str) -> list[DocChunk]:
        rows = self._conn.execute(
            "SELECT * FROM doc_chunks WHERE doc_id = ? ORDER BY seq_order ASC",
            (doc_id,),
        ).fetchall()
        return [self._row_to_chunk(r) for r in rows]

    def search_doc_chunks(
        self,
        query: str,
        *,
        doc_ids: list[str] | None = None,
        limit: int = 12,
    ) -> list[tuple[Document, DocChunk, float]]:
        fts_query = _sanitize_fts_query(query)
        if fts_query is None:
            return []
        params: list[Any] = [fts_query]
        doc_filter = ""
        if doc_ids:
            placeholders = ",".join("?" for _ in doc_ids)
            doc_filter = f" AND fts_chunks.doc_id IN ({placeholders})"
            params.extend(doc_ids)
        params.append(limit)
        sql = f"""
            SELECT dc.*, bm25(fts_chunks) AS rank_score
              FROM fts_chunks
              JOIN doc_chunks dc
                ON dc.doc_id = fts_chunks.doc_id AND dc.chunk_id = fts_chunks.chunk_id
             WHERE fts_chunks MATCH ? {doc_filter}
             ORDER BY rank_score ASC
             LIMIT ?
        """
        rows = self._conn.execute(sql, params).fetchall()
        doc_cache: dict[str, Document] = {}
        results: list[tuple[Document, DocChunk, float]] = []
        for r in rows:
            did = r["doc_id"]
            if did not in doc_cache:
                doc_cache[did] = self.get_document(did)
            results.append((doc_cache[did], self._row_to_chunk(r), float(-r["rank_score"])))
        return results

    def resolve_source_ref(
        self,
        source_ref: str,
    ) -> tuple[Document, DocChunk, list[DocChunk]] | None:
        """Resolve `doc_id#chunk_id` (or normalized arXiv/paper prefix) into chunk + context."""
        raw = source_ref.strip()
        if not raw:
            return None
        doc_part, _, chunk_part = raw.partition("#")
        doc_part = doc_part.strip()
        chunk_part = chunk_part.strip()

        candidates = [doc_part, doc_part.replace(":", "_").replace(".", "_")]
        doc: Document | None = None
        for cand in candidates:
            row = self._conn.execute("SELECT * FROM documents WHERE id = ?", (cand,)).fetchone()
            if row is not None:
                doc = self._row_to_document(row)
                break
        if doc is None:
            return None

        chunks = self.list_doc_chunks(doc.id)
        if not chunks:
            return None

        target_idx = 0
        if chunk_part:
            for idx, ch in enumerate(chunks):
                if ch.chunk_id == chunk_part or chunk_part.lower() in ch.section.lower():
                    target_idx = idx
                    break
        lo = max(0, target_idx - 1)
        hi = min(len(chunks), target_idx + 2)
        return doc, chunks[target_idx], chunks[lo:hi]

    # ------------------------------------------------------------------
    # Row Mappers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_document(row: sqlite3.Row) -> Document:
        return Document(
            id=row["id"],
            title=row["title"],
            authors=json.loads(row["authors_json"]),
            source_type=row["source_type"],
            source_uri=row["source_uri"],
            file_path=row["file_path"],
            page_count=row["page_count"],
            metadata=json.loads(row["metadata_json"]),
            created_at=_iso_to_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_chunk(row: sqlite3.Row) -> DocChunk:
        return DocChunk(
            doc_id=row["doc_id"],
            chunk_id=row["chunk_id"],
            page_no=row["page_no"],
            section=row["section"],
            text=row["text"],
            token_count=row["token_count"],
        )
