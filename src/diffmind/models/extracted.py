from __future__ import annotations

from pydantic import BaseModel, Field


class ExtractedBlock(BaseModel):
    text: str
    page: int
    font_size: float = 0.0
    is_bold: bool = False
    bbox: tuple[float, float, float, float] | None = None
    block_type: str = "text"  # text | heading_candidate


class ExtractedTable(BaseModel):
    page: int
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    caption: str | None = None


class ExtractedDocument(BaseModel):
    source_path: str
    source_name: str
    page_count: int
    metadata_title: str | None = None
    blocks: list[ExtractedBlock] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    full_text: str = ""
    bookmarks: list[tuple[int, str, int]] = Field(default_factory=list)
    # (level, title, page)


class SectionSlice(BaseModel):
    """Intermediate outline leaf before memory assembly."""

    section_id: str
    title: str
    level: int
    parent_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    order_index: int
    text: str
