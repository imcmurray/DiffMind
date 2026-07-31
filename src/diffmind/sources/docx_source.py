from __future__ import annotations

from pathlib import Path

from diffmind.models.extracted import ExtractedBlock, ExtractedDocument
from diffmind.sources.base import SourceError


def load_docx(path: str | Path, *, max_file_mb: float = 50.0) -> ExtractedDocument:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise SourceError(f"Not a file: {path}")

    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > max_file_mb:
        raise SourceError(f"DOCX exceeds max size {max_file_mb} MB ({size_mb:.1f} MB)")

    try:
        from docx import Document
    except ImportError as e:
        raise SourceError("python-docx is not installed") from e

    try:
        doc = Document(str(path))
    except Exception as e:
        raise SourceError(f"Failed to open DOCX {path.name}: {e}") from e

    blocks: list[ExtractedBlock] = []
    text_parts: list[str] = []
    for para in doc.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        style_name = (para.style.name if para.style is not None else "") or ""
        is_heading = style_name.lower().startswith("heading")
        is_bold = False
        for run in para.runs:
            if run.bold:
                is_bold = True
                break
        blocks.append(
            ExtractedBlock(
                text=text,
                page=1,
                font_size=14.0 if is_heading else 11.0,
                is_bold=is_bold or is_heading,
                block_type="heading_candidate" if is_heading else "text",
            )
        )
        text_parts.append(text)

    # Tables → plain text rows (resume skill grids, etc.)
    for table in doc.tables:
        for row in table.rows:
            cells = [(c.text or "").strip() for c in row.cells]
            line = " | ".join(c for c in cells if c)
            if line:
                blocks.append(ExtractedBlock(text=line, page=1, font_size=11.0))
                text_parts.append(line)

    full_text = "\n\n".join(text_parts).strip()
    if len(full_text) < 20:
        raise SourceError(f"No extractable text in {path.name}")

    core = doc.core_properties
    title = (core.title or "").strip() or None
    if title and title.casefold() in {"untitled", "unknown", "document"}:
        title = None

    return ExtractedDocument(
        source_path=str(path),
        source_name=path.name,
        page_count=1,
        metadata_title=title,
        blocks=blocks,
        tables=[],
        full_text=full_text,
        bookmarks=[],
    )
