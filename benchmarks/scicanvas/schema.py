"""Schema definitions for SciCanvas-Bench scientific composition tasks."""

from __future__ import annotations

from typing import Literal

from memcanvas.domain.models import CapsuleContract, EdgeRelation, NodeKind
from pydantic import BaseModel, Field


class PaperNodeSpec(BaseModel):
    node_id: str
    kind: NodeKind
    title: str
    content: str
    source_ref: str


class RelationSpec(BaseModel):
    src_id: str
    dst_id: str
    relation: EdgeRelation
    rationale: str = ""


class TopicSpec(BaseModel):
    topic_id: str
    title: str
    is_distractor: bool = False
    imports_topics: list[str] = Field(default_factory=list)
    nodes: list[PaperNodeSpec] = Field(default_factory=list)
    relations: list[RelationSpec] = Field(default_factory=list)
    initial_pack_contract: CapsuleContract
    initial_readme: str


class ConflictCriterion(BaseModel):
    name: str
    required_term_groups: list[list[str]]


class TaskGroundTruth(BaseModel):
    required_selections: dict[str, list[str]] = Field(default_factory=dict)
    required_components: list[str] = Field(default_factory=list)
    forbidden_negative_transfers: list[str] = Field(default_factory=list)
    expected_conflicts: list[ConflictCriterion] = Field(default_factory=list)
    required_citations: list[str] = Field(default_factory=list)
    forbidden_citations: list[str] = Field(default_factory=list)
    critical_hidden_sources: list[str] = Field(default_factory=list)
    strict_selections: bool = False
    minimum_citation_recall: float = Field(default=0.0, ge=0.0, le=1.0)
    valid_citations: list[str] = Field(default_factory=list)


class SciCompositionTask(BaseModel):
    task_id: str
    title: str
    category: Literal["composition_2hop", "recursive_2level", "distractor_3topic"]
    topics: list[TopicSpec]
    target_canvas_id: str
    target_title: str
    target_imports: list[str]
    composition_query: str
    task_prompt: str
    ground_truth: TaskGroundTruth
