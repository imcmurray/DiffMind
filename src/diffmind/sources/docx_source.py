from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from diffmind.models.extracted import ExtractedBlock, ExtractedDocument
from diffmind.sources.base import SourceError

if TYPE_CHECKING:
    from docx.table import Table


def _table_lines(table: Table) -> Iterator[str]:
    """Yield a table's text rows, each followed by the rows of its nested tables."""
    from docx.table import _Cell

    # Grid columns where the previous row has a cell that is part of a vertical merge.
    open_merges: set[int] = set()
    for row in table.rows:
        col = row.grid_cols_before
        row_merges: set[int] = set()
        cells: list[_Cell] = []
        # Physical cells, not row.cells, which repeats a merged cell per grid position.
        for tc in row._tr.tc_lst:
            if tc.vMerge is not None:
                row_merges.add(col)
            if tc.vMerge != "continue" or col not in open_merges:
                cells.append(_Cell(tc, table))
            col += tc.grid_span
        open_merges = row_merges

        texts = [(c.text or "").strip() for c in cells]
        line = " | ".join(t for t in texts if t)
        if line:
            yield line
        for cell in cells:
            for nested in cell.tables:
                yield from _table_lines(nested)


def load_docx(path: str | Path, *, max_file_mb: float = 50.0) -> ExtractedDocument:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise SourceError(f"Not a file: {path}")

    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > max_file_mb:
        raise SourceError(f"DOCX exceeds max size {max_file_mb} MB ({size_mb:.1f} MB)")

    try:
        from docx import Document
        from docx.table import Table
    except ImportError as e:
        raise SourceError("python-docx is not installed") from e

    try:
        doc = Document(str(path))
    except Exception as e:
        raise SourceError(f"Failed to open DOCX {path.name}: {e}") from e

    blocks: list[ExtractedBlock] = []
    text_parts: list[str] = []
    # Paragraphs and tables in body order, so a table stays under its heading.
    for item in doc.iter_inner_content():
        if isinstance(item, Table):
            # Tables → plain text rows (resume skill grids, etc.)
            for line in _table_lines(item):
                blocks.append(ExtractedBlock(text=line, page=1, font_size=11.0))
                text_parts.append(line)
            continue

        text = (item.text or "").strip()
        if not text:
            continue
        style_name = (item.style.name if item.style is not None else "") or ""
        is_heading = style_name.lower().startswith("heading")
        is_bold = False
        for run in item.runs:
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
