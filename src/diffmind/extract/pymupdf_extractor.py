from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path

import fitz  # PyMuPDF

from diffmind.models.extracted import ExtractedBlock, ExtractedDocument, ExtractedTable


class EmptyPDFError(Exception):
    """PDF has no extractable text (empty or scan-only)."""


@contextlib.contextmanager
def _silence_stdout() -> None:
    """PyMuPDF occasionally prints layout tips to stdout — keep CLI --json clean."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield


def extract_pdf(path: str | Path, *, max_pages: int = 100, max_file_mb: float = 50.0) -> ExtractedDocument:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)

    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > max_file_mb:
        raise ValueError(f"PDF exceeds max size {max_file_mb} MB ({size_mb:.1f} MB)")

    with _silence_stdout():
        return _extract_pdf_inner(path, max_pages=max_pages)


def _extract_pdf_inner(path: Path, *, max_pages: int) -> ExtractedDocument:
    doc = fitz.open(path)
    try:
        page_count = min(doc.page_count, max_pages)
        meta = doc.metadata or {}
        metadata_title = (meta.get("title") or "").strip() or None
        if metadata_title and metadata_title.casefold() in {"untitled", "unknown", "document"}:
            metadata_title = None

        bookmarks: list[tuple[int, str, int]] = []
        try:
            toc = doc.get_toc(simple=True) or []
            for level, title, page in toc:
                if title and str(title).strip():
                    bookmarks.append((int(level), str(title).strip(), max(1, int(page))))
        except Exception:
            bookmarks = []

        blocks: list[ExtractedBlock] = []
        text_parts: list[str] = []

        for page_index in range(page_count):
            page = doc[page_index]
            page_no = page_index + 1
            # dict extraction for font sizes
            d = page.get_text("dict")
            for block in d.get("blocks", []):
                if block.get("type") != 0:
                    continue
                lines_text: list[str] = []
                max_size = 0.0
                is_bold = False
                for line in block.get("lines", []):
                    spans = line.get("spans", [])
                    line_bits = []
                    for span in spans:
                        t = span.get("text", "")
                        if t:
                            line_bits.append(t)
                        max_size = max(max_size, float(span.get("size", 0) or 0))
                        font = (span.get("font") or "").lower()
                        if "bold" in font:
                            is_bold = True
                    if line_bits:
                        lines_text.append("".join(line_bits))
                text = "\n".join(lines_text).strip()
                if not text:
                    continue
                bbox = block.get("bbox")
                bb = tuple(float(x) for x in bbox) if bbox else None
                blocks.append(
                    ExtractedBlock(
                        text=text,
                        page=page_no,
                        font_size=max_size,
                        is_bold=is_bold,
                        bbox=bb,  # type: ignore[arg-type]
                    )
                )
                text_parts.append(text)

            # simple table heuristic via text tables is limited; skip complex tables M1
            # leave tables empty unless we find structured find_tables
            try:
                finder = page.find_tables()
                for tab in finder.tables:
                    raw = tab.extract()
                    if not raw:
                        continue
                    headers = [str(c or "").strip() for c in raw[0]]
                    rows = [[str(c or "").strip() for c in r] for r in raw[1:]]
                    if any(headers) or any(any(c for c in r) for r in rows):
                        blocks  # no-op keep for clarity
                        # store via document tables below
            except Exception:
                pass

        tables: list[ExtractedTable] = []
        for page_index in range(page_count):
            page = doc[page_index]
            page_no = page_index + 1
            try:
                finder = page.find_tables()
                for tab in finder.tables:
                    raw = tab.extract()
                    if not raw or len(raw) < 1:
                        continue
                    headers = [str(c or "").strip() for c in (raw[0] or [])]
                    rows = [[str(c or "").strip() for c in (r or [])] for r in raw[1:]]
                    tables.append(ExtractedTable(page=page_no, headers=headers, rows=rows))
            except Exception:
                continue

        full_text = "\n\n".join(text_parts).strip()
        if len(full_text) < 20:
            raise EmptyPDFError(f"No extractable text in {path.name} (empty or scan-only)")

        return ExtractedDocument(
            source_path=str(path),
            source_name=path.name,
            page_count=page_count,
            metadata_title=metadata_title,
            blocks=blocks,
            tables=tables,
            full_text=full_text,
            bookmarks=bookmarks,
        )
    finally:
        doc.close()


# keep module import quiet if fitz announces itself
os.environ.setdefault("PYMUPDF_SILENT", "1")
