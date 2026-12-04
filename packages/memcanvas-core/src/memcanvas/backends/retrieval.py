"""Shared local semantic retrieval for the dense, RAPTOR, and A-Mem baselines."""

from __future__ import annotations

import sqlite3
from array import array
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from math import hypot
from pathlib import Path
from threading import Lock
from typing import Any, Protocol

from memcanvas.domain.models import CompiledContext, DocChunk
from memcanvas.engine.composition import estimate_tokens
from memcanvas.runtime.cost import CostTracker
from memcanvas.runtime.llm import ChatMessage, LLMProvider, LLMResponse
from memcanvas.runtime.protocol import TaskState, ToolResult, ToolSpec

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


@dataclass(frozen=True)
class Passage:
    ref: str
    text: str
    links: tuple[str, ...] = ()

    @classmethod
    def from_chunk(cls, chunk: DocChunk) -> Passage:
        return cls(chunk.source_ref, chunk.text)

    def render(self) -> str:
        link_line = f"\nLinked entries: {', '.join(self.links)}" if self.links else ""
        return f"[{self.ref}]\n{self.text}{link_line}"


def _unit_vector(vector: tuple[float, ...]) -> tuple[float, ...]:
    norm = hypot(*vector)
    return tuple(value / norm for value in vector) if norm else vector


def _fit_passages(passages: Sequence[Passage], budget: int) -> tuple[str, list[str], list[str]]:
    blocks, included, omitted = [], [], []
    for passage in passages:
        block = passage.render()
        if estimate_tokens("\n\n".join([*blocks, block])) <= budget:
            blocks.append(block)
            included.append(passage.ref)
        else:
            omitted.append(passage.ref)
    return "\n\n".join(blocks), included, omitted


class SemanticMemoryBackend:
    """Rank normalized passage or note embeddings and expose budgeted retrieval tools."""

    name: str

    def __init__(self, embedder: TextEmbedder, *, top_k: int) -> None:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        self.embedder = embedder
        self.top_k = top_k
        self.passages: dict[str, Passage] = {}
        self.vectors: dict[str, tuple[float, ...]] = {}
        self._query_vector = lru_cache(maxsize=128)(self._embed_query)

    def add_passages(
        self, passages: Sequence[Passage], *, embedding_texts: Sequence[str] | None = None
    ) -> None:
        texts = embedding_texts if embedding_texts is not None else [p.text for p in passages]
        vectors = self.embedder.embed(texts)
        for passage, vector in zip(passages, vectors, strict=True):
            self.passages[passage.ref] = passage
            self.vectors[passage.ref] = _unit_vector(vector)

    def _embed_query(self, query: str) -> tuple[float, ...]:
        return _unit_vector(self.embedder.embed([query], query=True)[0])

    def rank(
        self, vector: tuple[float, ...], limit: int, refs: Sequence[str] | None = None
    ) -> list[Passage]:
        def score(ref: str) -> float:
            return sum(a * b for a, b in zip(vector, self.vectors[ref], strict=True))

        candidates = self.passages if refs is None else refs
        ordered = sorted(candidates, key=lambda ref: (-score(ref), ref))
        return [self.passages[ref] for ref in ordered[:limit]]

    def compile_working_context(
        self, agent_id: str, task_state: TaskState, budget: int
    ) -> CompiledContext:
        hits = self.rank(self._query_vector(task_state.query), self.top_k) if self.passages else []
        text, included, omitted = _fit_passages(hits, budget)
        return CompiledContext(
            canvas_id=task_state.canvas_id,
            token_budget=budget,
            estimated_tokens=estimate_tokens(text),
            text=text,
            included_refs=included,
            omitted_refs=omitted,
        )

    def get_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="search_memory",
                description="Retrieve relevant memory passages by semantic similarity.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 64},
                        "budget": {"type": "integer", "minimum": 1, "maximum": 2400},
                    },
                    "required": ["query"],
                },
            ),
            ToolSpec(
                name="inspect",
                description="Read a passage by reference and surface any linked memory entries.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "node_ref": {"type": "string"},
                        "query": {"type": "string"},
                        "budget": {"type": "integer", "minimum": 1, "maximum": 2400},
                    },
                    "required": ["node_ref"],
                },
            ),
        ]

    def execute_tool(self, agent_id: str, tool_name: str, args: dict[str, Any]) -> ToolResult:
        try:
            budget = max(1, min(int(args.get("budget", 1200)), 2400))
            if tool_name == "search_memory":
                limit = max(1, min(int(args.get("limit", self.top_k)), 64))
                hits = self.rank(self._query_vector(args["query"]), limit)
            elif tool_name == "inspect":
                passage = self.passages[args["node_ref"]]
                linked = [self.passages[ref] for ref in passage.links]
                if args.get("query") and linked:
                    vector = self._query_vector(args["query"])
                    linked = self.rank(vector, len(linked), passage.links)
                hits = [passage, *linked]
            else:
                return ToolResult(ok=False, error={"message": f"Unknown tool {tool_name!r}"})
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(ok=False, error={"message": str(exc)})
        text, included, omitted = _fit_passages(hits, budget)
        return ToolResult(ok=True, data={"text": text, "refs": included, "omitted_refs": omitted})


class IndexingModel:
    """Use the experiment's backbone and accounting for model-authored index entries."""

    def __init__(self, provider: LLMProvider, tracker: CostTracker | None) -> None:
        self.provider = provider
        self.tracker = tracker if tracker is not None else CostTracker()

    def generate(
        self, instruction: str, data: str, tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        response = self.provider.generate(
            [
                ChatMessage(role="system", content=instruction),
                ChatMessage(role="user", content=data),
            ],
            tools or [],
        )
        self.tracker.record_llm_call(
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            cache_hit_tokens=response.cache_hit_tokens,
            reasoning_tokens=response.reasoning_tokens,
            latency_ms=response.latency_ms,
        )
        return response

    def complete(self, instruction: str, data: str) -> str:
        response = self.generate(instruction, data)
        if not response.content.strip():
            raise ValueError("Indexing model returned an empty response.")
        return response.content.strip()
