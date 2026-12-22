from pydantic import BaseModel, Field


class QueueReorder(BaseModel, extra="forbid"):
    item_ids: list[str] = Field(min_length=1)
