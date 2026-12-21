"""Cosine top-k retrieval over raw, provenance-preserving source chunks."""

from __future__ import annotations

from collections.abc import Iterable

from memcanvas.domain.models import DocChunk

from memcanvas_eval.backends.retrieval import (
    FastEmbedder,
    Passage,
    SemanticMemoryBackend,
    TextEmbedder,
)


class DenseRAGBackend(SemanticMemoryBackend):
    name = "dense_rag"

    def __init__(
        self, chunks: Iterable[DocChunk], *, embedder: TextEmbedder | None = None, top_k: int = 20
    ) -> None:
        super().__init__(embedder if embedder is not None else FastEmbedder(), top_k=top_k)
        self.add_passages([Passage.from_chunk(chunk) for chunk in chunks])
