from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


class FactType(str, Enum):
    NUMBER = "number"
    MONEY = "money"
    PERCENT = "percent"
    DATE = "date"
    DURATION = "duration"
    NAME = "name"
    OBLIGATION = "obligation"
    DEFINITION = "definition"
    REFERENCE = "reference"
    OTHER = "other"


class ImpactHint(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNKNOWN = "unknown"


class EntityType(str, Enum):
    PERSON = "person"
    ORG = "org"
    PLACE = "place"
    PRODUCT = "product"
    ROLE = "role"
    OTHER = "other"


class FactSource(str, Enum):
    RULE = "rule"
    LLM = "llm"
    TABLE = "table"


class Fact(BaseModel):
    fact_id: str
    fact_key: str
    fact_type: FactType
    label: str
    value_raw: str
    value_normalized: str | None = None
    unit: str | None = None
    section_id: str
    page: int | None = None
    context_snippet: str | None = None
    context_hash: str
    impact_hint: ImpactHint = ImpactHint.UNKNOWN
    confidence: float = Field(ge=0.0, le=1.0, default=0.8)
    source: FactSource = FactSource.RULE
    span_start: int | None = None
    span_end: int | None = None


class Entity(BaseModel):
    entity_id: str
    name: str
    name_normalized: str
    entity_type: EntityType
    aliases: list[str] = Field(default_factory=list)
    section_ids: list[str] = Field(default_factory=list)
    mentions: int = 1


class Claim(BaseModel):
    claim_id: str
    text: str
    section_id: str
    polarity: Literal["asserts", "requires", "prohibits", "allows", "notes"] = "asserts"
    impact_hint: ImpactHint = ImpactHint.UNKNOWN
    source: Literal["extractive", "llm"] = "extractive"


class TableMemory(BaseModel):
    table_id: str
    section_id: str
    page: int | None = None
    caption: str | None = None
    headers: list[str] = Field(default_factory=list)
    headers_normalized: list[str] = Field(default_factory=list)
    row_count: int = 0
    rows: list[list[str]] = Field(default_factory=list)
    rows_truncated: bool = False
    row_multiset_hash: str = ""
    summary: str | None = None


class SectionMemory(BaseModel):
    section_id: str
    title: str
    level: int
    parent_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    order_index: int
    summary: str
    key_claims: list[Claim] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    table_ids: list[str] = Field(default_factory=list)
    text_digest: str
    text_preview: str
    text_char_count: int = 0
    body_text: str
    body_truncated: bool = False
    raw_text: str | None = None
    semantic_tags: list[str] = Field(default_factory=list)


class OutlineNode(BaseModel):
    section_id: str
    title: str
    level: int
    children: list[OutlineNode] = Field(default_factory=list)


class DocumentProfile(BaseModel):
    title: str | None = None
    doc_type: str | None = None
    audience: str | None = None
    human_summary: str
    language: str = "en"
    title_source: Literal["pdf_metadata", "first_heading", "llm", "filename"] = "first_heading"


class MemoryMeta(BaseModel):
    memory_id: str
    schema_version: int = SCHEMA_VERSION
    created_at: datetime
    source_path: str | None = None
    source_name: str | None = None
    content_hash: str
    doc_fingerprint: str
    page_count: int
    extractor: str = "pymupdf"
    outline_strategy: str = "unknown"
    llm_provider: str | None = None
    llm_model: str | None = None
    builder_version: str = "0.1.0"
    enrich_mode: Literal["llm", "structure_only"] = "structure_only"


class DocumentMemory(BaseModel):
    meta: MemoryMeta
    profile: DocumentProfile
    outline: list[OutlineNode]
    sections: dict[str, SectionMemory]
    fact_ledger: list[Fact]
    entity_index: list[Entity]
    tables: list[TableMemory] = Field(default_factory=list)
    section_embeddings: dict[str, list[float]] | None = None
    extras: dict[str, Any] = Field(default_factory=dict)
