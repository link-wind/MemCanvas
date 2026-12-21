"""A-Mem: online note construction, vector-neighbor linking, and memory evolution."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable

from memcanvas.domain.models import DocChunk
from memcanvas_eval.runtime.agent_runtime import _extract_json_object
from memcanvas_eval.runtime.cost import CostTracker
from memcanvas_eval.runtime.llm import LLMProvider
from memcanvas_eval.runtime.protocol import ToolSpec
from pydantic import BaseModel, Field, ValidationError, field_validator

from memcanvas_eval.backends.retrieval import (
    FastEmbedder,
    IndexingModel,
    Passage,
    SemanticMemoryBackend,
    TextEmbedder,
    _unit_vector,
)

logger = logging.getLogger(__name__)

_NOTE_PROMPT = (
    "Create an atomic research memory note from the supplied passage. Identify its context "
    "in one sentence, its principal keywords, and short category tags. Preserve qualifications. "
    'Return JSON only with keys "context" (string), "keywords" and "tags" (string arrays).'
)
_EVOLVE_PROMPT = (
    "Organize a Zettelkasten. Inspect the new note and its embedding nearest neighbors. "
    "Link only notes with a meaningful relationship. Decide which existing notes need changed "
    "context, keywords or tags after seeing the new note. Retain the original evidence and scope. "
    'Return JSON only: {"links": ["neighbor ref"], "updates": '
    '[{"ref": "neighbor ref", "context": "...", "keywords": ["..."], "tags": ["..."]}]}. '
    "Use exact neighbor refs. Empty arrays are allowed."
)


class NoteAttributes(BaseModel):
    context: str = Field(min_length=1)
    keywords: list[str]
    tags: list[str]


class _NoteUpdate(NoteAttributes):
    ref: str = Field(min_length=1)


class _MemoryChanges(BaseModel):
    links: list[str]
    updates: list[_NoteUpdate]

    @field_validator("updates", mode="before")
    @classmethod
    def _valid_updates(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        updates = []
        for index, entry in enumerate(value):
            try:
                updates.append(_NoteUpdate.model_validate(entry))
            except ValidationError as exc:
                fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
                logger.warning("Skipping invalid A-Mem updates[%d] (%s)", index, fields)
        return updates


class AMemBackend(SemanticMemoryBackend):
    """Construct notes from raw chunks in order, and re-embed evolved attributes."""

    name = "amem"

    def __init__(
        self,
        chunks: Iterable[DocChunk],
        *,
        provider: LLMProvider,
        embedder: TextEmbedder | None = None,
        tracker: CostTracker | None = None,
        top_k: int = 20,
        neighbor_k: int = 5,
        compact_neighbors: bool = False,
    ) -> None:
        super().__init__(embedder if embedder is not None else FastEmbedder(), top_k=top_k)
        if neighbor_k < 1:
            raise ValueError("neighbor_k must be positive")
        self._neighbor_k = neighbor_k
        self._compact_neighbors = compact_neighbors
        self._indexer = IndexingModel(provider, tracker)
        self._original_text: dict[str, str] = {}
        self.attributes: dict[str, NoteAttributes] = {}
        self.evolution_count = 0
        for chunk in chunks:
            self.add_chunk(chunk)

    @staticmethod
    def _describe(text: str, attributes: NoteAttributes) -> str:
        return (
            f"{text}\nContext: {attributes.context}\n"
            f"Keywords: {', '.join(attributes.keywords)}\nTags: {', '.join(attributes.tags)}"
        )

    def _structured[T: BaseModel](self, instruction: str, data: str, schema: type[T]) -> T:
        try:
            response = self._indexer.generate(instruction, data)
            return schema.model_validate(_extract_json_object(response.content))
        except (ValidationError, RuntimeError) as exc:
            if isinstance(exc, RuntimeError) and "whole output spent on reasoning" not in str(exc):
                raise

        tool = ToolSpec(
            name="submit_memory_record",
            description="Submit the complete structured memory record.",
            parameters_schema=schema.model_json_schema(),
        )
        response = self._indexer.generate(
            f"{instruction}\nSubmit the result with submit_memory_record. Use concise contexts "
            "and short keywords and tags so the whole record fits in one call.",
            data,
            [tool],
        )
        for call in response.tool_calls:
            if call.name == tool.name:
                return schema.model_validate(call.arguments)
        return schema.model_validate(_extract_json_object(response.content))

    def add_chunk(self, chunk: DocChunk) -> None:
        ref = chunk.source_ref
        if ref in self.attributes:
            raise ValueError(f"A-Mem already contains {ref}.")
        attrs = self._structured(_NOTE_PROMPT, Passage.from_chunk(chunk).render(), NoteAttributes)
        text = self._describe(chunk.text, attrs)
        # Rank neighbors with the new note's document vector, as in construction.
        vector = _unit_vector(self.embedder.embed([text])[0])
        neighbors = self.rank(vector, self._neighbor_k) if self.passages else []
        changes = _MemoryChanges(links=[], updates=[])
        if neighbors:
            new_note = attrs.model_dump() if self._compact_neighbors else text
            candidates = [
                {
                    "ref": passage.ref,
                    "note": (self.attributes[passage.ref].model_dump()
                             if self._compact_neighbors else passage.text),
                }
                for passage in neighbors
            ]
            bundle = json.dumps(
                {"new_note": {"ref": ref, "note": new_note}, "neighbors": candidates},
                ensure_ascii=False,
            )
            changes = self._structured(_EVOLVE_PROMPT, bundle, _MemoryChanges)

        allowed = {p.ref for p in neighbors}
        linked = tuple(dict.fromkeys(r for r in changes.links if r in allowed))
        updates = {
            update.ref: NoteAttributes(
                context=update.context, keywords=update.keywords, tags=update.tags
            )
            for update in changes.updates
            if update.ref in allowed
        }
        passages = [Passage(ref, text, linked)]
        for old_ref in dict.fromkeys([*linked, *updates]):
            old = self.passages[old_ref]
            old_text = (
                self._describe(self._original_text[old_ref], updates[old_ref])
                if old_ref in updates
                else old.text
            )
            links = (*old.links, ref) if old_ref in linked else old.links
            passages.append(Passage(old_ref, old_text, links))

        self.add_passages(passages)
        self._original_text[ref] = chunk.text
        self.evolution_count += sum(attrs != self.attributes[key] for key, attrs in updates.items())
        self.attributes.update(updates)
        self.attributes[ref] = attrs
