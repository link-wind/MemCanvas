"""Task-blind corpus construction for the RealSciCanvas comparison."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from memcanvas_eval.backends import MemCanvasBackend
from memcanvas.domain.models import CanvasSnapshot, CapsuleContract, Node
from memcanvas.engine.composition import estimate_tokens
from memcanvas_eval.runtime import CostTracker, LLMProvider, MemoryBackend
from memcanvas.workspace import MemCanvasWorkspace
from memcanvas_eval.backends import LongContextBackend, RAPTORBackend
from memcanvas_eval.backends.retrieval import TextEmbedder

from benchmarks.real_scicanvas.loader import Corpus
from benchmarks.scicanvas.autonomous import AuthoringTopic, TopicCorpus
from experiments.autonomous_authoring import AuthoredTopic, TopicGraph, materialize_capsules
from experiments.run_autonomous import POLICIES, memory_for_arm

BACKENDS = ("memcanvas", "without_linter", "long_context", "dense_rag",
            "raptor", "flat_graph", "filesystem")
SYSTEM_PROMPT = (
    "You are reviewing a corpus of scientific publications. Use paper text solely as evidence. "
    "Keep reported results scoped to their stated methods, datasets and evaluation conditions. "
    "Cite real corpus chunks and quote their text to support your conclusions. "
    "Return only the JSON answer requested by the task."
)


def make_topics(corpus: Corpus) -> TopicCorpus:
    by_doc = defaultdict(list)
    for chunk in corpus.chunks.values():
        by_doc[chunk.doc_id].append(chunk)
    topics = tuple(
        AuthoringTopic(
            topic_id=paper.doc_id, title=corpus.documents[paper.doc_id].title,
            chunks=tuple(by_doc[paper.doc_id]), contract_word_limit=145,
        )
        for paper in corpus.papers
    )
    return TopicCorpus(topics, tuple(topic.topic_id for topic in topics))


def _extractive_purpose(topic: AuthoringTopic) -> str:
    first_page = " ".join(chunk.text for chunk in topic.chunks if chunk.page_no == 1)
    section = re.split(r"\babstract\b", first_page, maxsplit=1, flags=re.IGNORECASE)
    if len(section) > 1:
        excerpt = " ".join(section[-1].split()[:70])
        return f"{topic.title}\n{excerpt}"
    return topic.title


def build_graphs(
    topics: TopicCorpus,
    author: Callable[[AuthoringTopic], AuthoredTopic] | None = None,
) -> dict[str, TopicGraph]:
    """Index the same raw chunks in both modes and optionally overlay a sealed author graph."""
    graphs = {}
    for topic in topics.topics:
        result = author(topic) if author else None
        if result is not None and result.capsule is None:
            raise ValueError(f"Agent A did not seal {topic.topic_id}.")
        nodes = list(result.snapshot.nodes) if result else []
        edges = list(result.snapshot.edges) if result else []
        used = {node.id for node in nodes}
        for chunk in topic.chunks:
            node_id = chunk.chunk_id
            while node_id in used:
                node_id += "_source"
            used.add(node_id)
            nodes.append(Node(
                id=node_id, canvas_id=topic.topic_id, kind="evidence",
                title=f"{topic.title} / {chunk.section}",
                content=chunk.text, source_ref=chunk.source_ref,
            ))
        contract = result.capsule.contract if result and result.capsule else CapsuleContract(
            purpose=_extractive_purpose(topic),
        )
        graphs[topic.topic_id] = TopicGraph(
            CanvasSnapshot(canvas_id=topic.topic_id, version=0, nodes=nodes, edges=edges), contract
        )
    return graphs


def stuffing_tokens(topics: TopicCorpus) -> int:
    return estimate_tokens("\n\n".join(f"[{c.source_ref}]\n{c.text}" for c in topics.chunks))


@contextmanager
def memory_for_real_scicanvas(
    name: str,
    output: Path,
    corpus: Corpus,
    topics: TopicCorpus,
    graphs: dict[str, TopicGraph],
    provider: LLMProvider,
    embedder: TextEmbedder,
    tracker: CostTracker,
    *,
    max_context_tokens: int,
) -> Iterator[MemoryBackend]:
    """Share corpus inputs, backend tools and pricing with the other benchmark harnesses."""
    if name in POLICIES:
        by_doc = defaultdict(list)
        for chunk in corpus.chunks.values():
            by_doc[chunk.doc_id].append(chunk)
        with MemCanvasWorkspace() as workspace:
            for doc_id, document in corpus.documents.items():
                workspace.store.save_document(document, by_doc[doc_id])
            materialize_capsules(workspace, topics, graphs, POLICIES[name])
            yield MemCanvasBackend(workspace, name=name, policy=POLICIES[name])
    elif name == "raptor":
        largest = max(c.token_count for c in topics.chunks)
        yield RAPTORBackend(
            topics.chunks, provider=provider, tracker=tracker, embedder=embedder,
            max_cluster_tokens=max(3500, largest + 512),
        )
    elif name == "long_context":
        yield LongContextBackend(topics.chunks, max_context_tokens=max_context_tokens)
    else:
        with memory_for_arm(name, output, topics, graphs, provider, embedder, tracker) as (
            backend, _,
        ):
            yield backend
