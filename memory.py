"""Independent author-memory records, not player state."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MemoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    category: Literal["character", "location", "object", "knowledge", "event", "world_fact", "keyword"]
    description: str = Field(min_length=1)
    source_passage: str = Field(min_length=1)


class SceneMemory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entries: list[MemoryEntry]
