"""RAPTOR: soft global/local clustering, recursive summaries, and collapsed-tree retrieval."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from memcanvas.domain.models import DocChunk
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime.cost import CostTracker
from memcanvas_eval.runtime.llm import LLMProvider

from memcanvas_eval.backends.retrieval import (
    FastEmbedder,
    IndexingModel,
    Passage,
    SemanticMemoryBackend,
    TextEmbedder,
)

_SUMMARY_PROMPT = (
    "Summarize these passages as one concise, self-contained research note (up to 200 words). "
    "Integrate related results and retain scope, exceptions, disagreements and numerical findings. "
    "Preserve original paper citations for each result using only the given source references."
)


def _soft_clusters(
    vectors: Sequence[tuple[float, ...]], *, neighbors: int, seed: int
) -> list[tuple[int, ...]]:
    import numpy as np
    from sklearn.mixture import GaussianMixture
    from umap import UMAP

    size = len(vectors)
    dimension = min(10, len(vectors[0]))
    distinct = len(set(vectors))
    if size <= dimension + 1 or distinct < 2:
        return [tuple(range(size))]
    reduced = (
        UMAP(
            n_components=dimension,
            n_neighbors=min(neighbors, size - 1),
            metric="cosine",
            init="random",
            n_jobs=1,
            random_state=seed,
        )
        .fit_transform(np.asarray(vectors, dtype=np.float32))
        .astype(np.float64)
    )
    best = None
    best_bic = float("inf")
    for count in range(1, min(50, distinct, size - 1) + 1):
        model = GaussianMixture(n_components=count, random_state=seed, reg_covar=1e-5)
        try:
            model.fit(reduced)
        except ValueError as exc:
            if "ill-defined empirical covariance" not in str(exc):
                raise
            continue
        bic = model.bic(reduced)
        if bic < best_bic:
            best, best_bic = model, bic
    if best is None:
        raise ValueError("No RAPTOR mixture candidate converged on finite covariance.")
    posterior = best.predict_proba(reduced)
    groups: list[list[int]] = [[] for _ in range(best.n_components)]
    for index, probabilities in enumerate(posterior):
        memberships = np.flatnonzero(probabilities > 0.1)
        if not len(memberships):
            memberships = np.array([probabilities.argmax()])
        for cluster in memberships:
            groups[cluster].append(index)
    return [tuple(group) for group in groups if group]


class RAPTORBackend(SemanticMemoryBackend):
    """Re-embed each summary layer, retrieve over all levels, and inspect summary children."""

    name = "raptor"

    def __init__(
        self,
        chunks: Iterable[DocChunk],
        *,
        provider: LLMProvider,
        embedder: TextEmbedder | None = None,
        tracker: CostTracker | None = None,
        top_k: int = 20,
        max_layers: int = 5,
        max_cluster_tokens: int = 3500,
        seed: int = 42,
    ) -> None:
        super().__init__(embedder if embedder is not None else FastEmbedder(), top_k=top_k)
        self._seed = seed
        self._max_cluster_tokens = max_cluster_tokens
        leaves = [Passage.from_chunk(chunk) for chunk in chunks]
        self.add_passages(leaves)
        self.layers: list[tuple[str, ...]] = [tuple(p.ref for p in leaves)]
        indexer = IndexingModel(provider, tracker)
        for level in range(1, max_layers + 1):
            children = self.layers[-1]
            if len(children) <= 1:
                break
            groups = self._bounded_groups(children)
            if len(groups) >= len(children):
                # A layer of singleton/overlapping groups cannot coarsen the index.
                groups = self._pack_groups(children)
            if len(groups) >= len(children):
                break
            parents = [
                Passage(
                    ref=f"raptor:{level}:{index}",
                    text=indexer.complete(_SUMMARY_PROMPT, self._cluster_text(group)),
                    links=group,
                )
                for index, group in enumerate(groups, 1)
            ]
            self.add_passages(parents)
            self.layers.append(tuple(p.ref for p in parents))

    def _cluster_text(self, refs: tuple[str, ...]) -> str:
        return "\n\n".join(f"[{ref}]\n{self.passages[ref].text}" for ref in refs)

    def _bounded_groups(self, refs: tuple[str, ...]) -> list[tuple[str, ...]]:
        vectors = [self.vectors[ref] for ref in refs]
        neighbors = max(2, int(len(vectors) ** 0.5))
        global_groups = _soft_clusters(vectors, neighbors=neighbors, seed=self._seed)
        local_groups: list[tuple[str, ...]] = []
        for group in global_groups:
            local_vectors = [vectors[index] for index in group]
            for local in _soft_clusters(local_vectors, neighbors=10, seed=self._seed):
                local_groups.append(tuple(refs[group[index]] for index in local))

        result: list[tuple[str, ...]] = []
        for group_refs in dict.fromkeys(local_groups):
            if estimate_tokens(self._cluster_text(group_refs)) <= self._max_cluster_tokens:
                result.append(group_refs)
            elif len(group_refs) < len(refs):
                result.extend(self._bounded_groups(group_refs))
            else:
                result.extend(self._pack_groups(group_refs))
        return list(dict.fromkeys(result))

    def _pack_groups(self, refs: tuple[str, ...]) -> list[tuple[str, ...]]:
        """Split a cluster on passage boundaries if clustering cannot reduce it further."""
        groups: list[tuple[str, ...]] = []
        current: list[str] = []
        for ref in refs:
            if estimate_tokens(self._cluster_text((ref,))) > self._max_cluster_tokens:
                raise ValueError(f"Passage {ref} exceeds the RAPTOR summarization budget.")
            if estimate_tokens(self._cluster_text((*current, ref))) > self._max_cluster_tokens:
                groups.append(tuple(current))
                current = []
            current.append(ref)
        if current:
            groups.append(tuple(current))
        return groups
