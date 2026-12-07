"""Text embedding interface and optional local BGE implementation."""

from __future__ import annotations

import sqlite3
from array import array
from collections.abc import Sequence
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Protocol

BGE_MODEL = "BAAI/bge-small-en-v1.5"


class TextEmbedder(Protocol):
    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]: ...


class FastEmbedder:
    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        local_files_only: bool = False,
        vector_cache_db: str | Path | None = None,
        threads: int | None = 4,
    ) -> None:
        from fastembed import TextEmbedding

        self._model_name = BGE_MODEL
        self._vector_db = Path(vector_cache_db) if vector_cache_db is not None else None
        if self._vector_db is None and cache_dir is not None:
            self._vector_db = Path(cache_dir) / "vectors.sqlite"
        self._lock = Lock()
        if self._vector_db is not None:
            self._vector_db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._vector_db, timeout=30)) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS embeddings ("
                    "model TEXT, is_query INTEGER, text_sha256 TEXT, vec BLOB, "
                    "PRIMARY KEY (model, is_query, text_sha256))"
                )
        self._model = TextEmbedding(
            model_name=self._model_name,
            cache_dir=str(cache_dir) if cache_dir is not None else None,
            local_files_only=local_files_only,
            threads=threads,
        )

    def _infer(self, texts: Sequence[str], query: bool) -> list[tuple[float, ...]]:
        vectors = self._model.query_embed(texts) if query else self._model.embed(texts)
        return [tuple(vector.tolist()) for vector in vectors]

    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]:
        if not texts:
            return []
        unique = list(dict.fromkeys(texts))
        with self._lock:
            if self._vector_db is None:
                vectors = dict(zip(unique, self._infer(unique, query), strict=True))
            else:
                with closing(sqlite3.connect(self._vector_db, timeout=30)) as db:
                    vectors = self._cached_embeddings(db, unique, query)
        return [vectors[text] for text in texts]

    def _cached_embeddings(
        self, db: sqlite3.Connection, texts: list[str], query: bool
    ) -> dict[str, tuple[float, ...]]:
        keys = {text: (self._model_name, int(query), sha256(text.encode()).hexdigest())
                for text in texts}
        vectors = {}
        missing = []
        for text, key in keys.items():
            row = db.execute(
                "SELECT vec FROM embeddings WHERE model = ? AND is_query = ? AND text_sha256 = ?",
                key,
            ).fetchone()
            if row is None:
                missing.append(text)
            else:
                vector = array("f")
                vector.frombytes(row[0])
                vectors[text] = tuple(vector)

        if missing:
            inferred = self._infer(missing, query)
            rows = []
            for text, vector in zip(missing, inferred, strict=True):
                packed = array("f", vector)
                rows.append((*keys[text], packed.tobytes()))
                vectors[text] = tuple(packed)
            with db:
                db.executemany("INSERT OR IGNORE INTO embeddings VALUES (?, ?, ?, ?)", rows)
        return vectors

