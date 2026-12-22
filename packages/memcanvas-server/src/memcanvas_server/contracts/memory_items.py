"""Project-memory list and mutation contracts."""

from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, StringConstraints

Category = Literal["decision", "constraint", "convention", "architecture"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class EditMemory(BaseModel, extra="forbid"):
    title: Text | None = None
    content: Text | None = None
    category: Category | None = None


class AddMemory(EditMemory):
    content: Text
    category: Category = "decision"


class ForgetMemory(BaseModel):
    run_id: str | None = None


class MemoryItem(TypedDict):
    id: str
    kind: str
    category: Category
    title: str
    content: str
    provenance: str
    auto_captured: bool
    source_run_id: str | None
    source_refs: list[str]
    drifted: bool
    drifted_files: list[str]
    pinned: bool
    created_at: str
    updated_at: str


class MemoryItems(TypedDict):
    canvas_id: str
    working_rev: int
    forgotten_count: int
    items: list[MemoryItem]


class ForgottenMemory(TypedDict):
    id: str
    canvas_id: str
    node_id: str | None
    title: str
    content: str
    source_run_id: str | None
    forgotten_at: str


class SavedMemory(TypedDict):
    item: MemoryItem
    working_rev: int


class ForgetResult(TypedDict):
    forgotten_id: str
    node_id: str
    working_rev: int


class RestoreResult(TypedDict):
    restored_node_id: str
    working_rev: int
