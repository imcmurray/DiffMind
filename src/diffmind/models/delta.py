from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from diffmind.models.memory import FactType, ImpactHint


class ChangeClass(str, Enum):
    SECTION_ADDED = "section_added"
    SECTION_REMOVED = "section_removed"
    SECTION_RENAMED = "section_renamed"
    SECTION_REORDERED = "section_reordered"
    SECTION_MODIFIED = "section_modified"
    FACT_ADDED = "fact_added"
    FACT_REMOVED = "fact_removed"
    FACT_CHANGED = "fact_changed"
    FACT_MOVED = "fact_moved"
    ENTITY_ADDED = "entity_added"
    ENTITY_REMOVED = "entity_removed"
    TABLE_ADDED = "table_added"
    TABLE_REMOVED = "table_removed"
    TABLE_CHANGED = "table_changed"
    SEMANTIC_SHIFT = "semantic_shift"


class ChangeItem(BaseModel):
    change_id: str
    change_class: ChangeClass
    impact: ImpactHint
    title: str
    description: str
    why_it_matters: str | None = None
    section_old: str | None = None
    section_new: str | None = None
    before: str | None = None
    after: str | None = None
    fact_type: FactType | None = None
    related_ids: list[str] = Field(default_factory=list)
    confidence: float = 0.8
    source_stage: Literal["align", "fact", "table", "entity", "semantic", "report"] = "fact"


class NarrativeSection(BaseModel):
    heading: str
    bullets: list[str]


class ChangeReport(BaseModel):
    schema_version: int = 1
    old_memory_id: str
    new_memory_id: str | None = None
    new_content_hash: str | None = None
    generated_at: datetime
    fingerprint_similarity: float | None = None
    identity_warning: bool = False
    executive_summary: str
    narrative_sections: list[NarrativeSection] = Field(default_factory=list)
    changes: list[ChangeItem]
    unchanged_section_count: int = 0
    stats: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    llm_used: bool = False
