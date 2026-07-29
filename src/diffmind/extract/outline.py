from __future__ import annotations

import re
from dataclasses import dataclass

from diffmind.models.extracted import ExtractedDocument, SectionSlice
from diffmind.util.text import collapse_ws

_NUMBERED = re.compile(
    r"^(?:"
    r"(?:\d+\.)+\d*"  # 1. / 1.2.3
    r"|[A-Z]\."  # A.
    r"|Article\s+\d+"
    r"|Section\s+\d+"
    r"|CHAPTER\s+\d+"
    r")\s+\S",
    re.IGNORECASE,
)


@dataclass
class OutlineBuildResult:
    slices: list[SectionSlice]
    strategy: str
    outline_tree_titles: list[tuple[str, int, str | None]]  # id, level, parent


def build_outline(
    extracted: ExtractedDocument,
    *,
    max_section_chars: int = 6000,
) -> OutlineBuildResult:
    # Prefer numbered headings in body text (works for simple reportlab fixtures)
    numbered = _from_numbered(extracted, max_section_chars)
    if numbered.slices and numbered.strategy == "numbered" and len(numbered.slices) >= 2:
        return numbered

    if extracted.bookmarks:
        result = _from_bookmarks(extracted, max_section_chars)
        if result.slices and len(result.slices) >= 2:
            return result

    font_result = _from_font_headings(extracted, max_section_chars)
    if font_result.slices and font_result.strategy == "font" and len(font_result.slices) >= 2:
        return font_result

    if numbered.slices and numbered.strategy == "numbered":
        return numbered

    return _page_chunks(extracted, max_section_chars)


def _split_leaf(text: str, max_chars: int) -> list[str]:
    text = text or ""
    if len(text) <= max_chars:
        return [text] if text else [""]
    parts: list[str] = []
    i = 0
    while i < len(text):
        end = min(i + max_chars, len(text))
        if end < len(text):
            # prefer break on paragraph
            cut = text.rfind("\n\n", i, end)
            if cut <= i + max_chars // 2:
                cut = text.rfind("\n", i, end)
            if cut <= i + max_chars // 2:
                cut = end
            end = cut
        chunk = text[i:end].strip()
        if chunk:
            parts.append(chunk)
        i = end if end > i else i + max_chars
    return parts or [text[:max_chars]]


def _make_slices(
    sections: list[tuple[str, int, str | None, int | None, int | None, str]],
    max_chars: int,
) -> list[SectionSlice]:
    """sections: title, level, parent_title_or_id, page_start, page_end, text"""
    slices: list[SectionSlice] = []
    order = 0
    id_counter = 0
    for title, level, parent, p0, p1, text in sections:
        chunks = _split_leaf(text, max_chars)
        for ci, chunk in enumerate(chunks):
            sid = f"s{id_counter}"
            id_counter += 1
            t = title if ci == 0 else f"{title} (cont. {ci + 1})"
            slices.append(
                SectionSlice(
                    section_id=sid,
                    title=t,
                    level=level,
                    parent_id=parent if ci == 0 else None,
                    page_start=p0,
                    page_end=p1,
                    order_index=order,
                    text=chunk,
                )
            )
            order += 1
    return slices


def _from_bookmarks(extracted: ExtractedDocument, max_chars: int) -> OutlineBuildResult:
    if not extracted.bookmarks:
        return OutlineBuildResult([], "none", [])

    # Map page -> blocks text
    by_page: dict[int, list[str]] = {}
    for b in extracted.blocks:
        by_page.setdefault(b.page, []).append(b.text)

    bm = sorted(extracted.bookmarks, key=lambda x: (x[2], -x[0]))
    # Use document order of bookmarks as they appear in TOC
    bm = sorted(extracted.bookmarks, key=lambda x: (x[2], extracted.bookmarks.index(x)))

    sections: list[tuple[str, int, str | None, int | None, int | None, str]] = []
    for i, (level, title, page) in enumerate(bm):
        next_page = bm[i + 1][2] if i + 1 < len(bm) else extracted.page_count + 1
        texts = []
        for p in range(page, min(next_page, extracted.page_count + 1)):
            texts.extend(by_page.get(p, []))
        body = "\n\n".join(texts)
        # strip leading title line if present
        body = _strip_leading_title(body, title)
        sections.append((title, level, None, page, min(next_page - 1, extracted.page_count), body))

    if not any(s[5].strip() for s in sections):
        return OutlineBuildResult([], "none", [])

    slices = _make_slices(sections, max_chars)
    return OutlineBuildResult(slices, "bookmarks", [])


def _strip_leading_title(body: str, title: str) -> str:
    lines = body.splitlines()
    if lines and collapse_ws(lines[0]).casefold() == collapse_ws(title).casefold():
        return "\n".join(lines[1:]).strip()
    return body


def _from_font_headings(extracted: ExtractedDocument, max_chars: int) -> OutlineBuildResult:
    sizes = [b.font_size for b in extracted.blocks if b.font_size > 0]
    if not sizes:
        return OutlineBuildResult([], "none", [])
    avg = sum(sizes) / len(sizes)
    # heading if notably larger than average or bold short line
    headings_idx: list[int] = []
    for i, b in enumerate(extracted.blocks):
        line = collapse_ws(b.text)
        if not line or len(line) > 120:
            continue
        if b.font_size >= avg * 1.25 or (b.is_bold and len(line) < 80 and b.font_size >= avg * 1.05):
            # single-line-ish
            if "\n" not in b.text.strip() or len(b.text.strip().splitlines()) <= 2:
                headings_idx.append(i)

    if len(headings_idx) < 2:
        return OutlineBuildResult([], "none", [])

    sections: list[tuple[str, int, str | None, int | None, int | None, str]] = []
    for hi, bi in enumerate(headings_idx):
        b = extracted.blocks[bi]
        end = headings_idx[hi + 1] if hi + 1 < len(headings_idx) else len(extracted.blocks)
        body_blocks = extracted.blocks[bi + 1 : end]
        body = "\n\n".join(x.text for x in body_blocks)
        title = collapse_ws(b.text.splitlines()[0])
        sections.append((title, 1, None, b.page, body_blocks[-1].page if body_blocks else b.page, body))

    slices = _make_slices(sections, max_chars)
    return OutlineBuildResult(slices, "font", [])


def _from_numbered(extracted: ExtractedDocument, max_chars: int) -> OutlineBuildResult:
    # Prefer line-level split of full_text so reportlab/single-block PDFs still section
    lines = extracted.full_text.splitlines()
    heading_lines: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        cl = collapse_ws(line)
        if cl and _NUMBERED.match(cl) and len(cl) < 120:
            heading_lines.append((i, cl))

    if len(heading_lines) >= 2:
        sections: list[tuple[str, int, str | None, int | None, int | None, str]] = []
        for hi, (li, title) in enumerate(heading_lines):
            end_line = heading_lines[hi + 1][0] if hi + 1 < len(heading_lines) else len(lines)
            body = "\n".join(lines[li + 1 : end_line]).strip()
            sections.append((title, 1, None, 1, extracted.page_count, body))
        slices = _make_slices(sections, max_chars)
        return OutlineBuildResult(slices, "numbered", [])

    headings_idx: list[int] = []
    for i, b in enumerate(extracted.blocks):
        line = collapse_ws(b.text.splitlines()[0] if b.text else "")
        if line and _NUMBERED.match(line) and len(line) < 120:
            headings_idx.append(i)
    if len(headings_idx) < 2:
        return OutlineBuildResult([], "none", [])

    sections = []
    for hi, bi in enumerate(headings_idx):
        b = extracted.blocks[bi]
        end = headings_idx[hi + 1] if hi + 1 < len(headings_idx) else len(extracted.blocks)
        body_blocks = extracted.blocks[bi + 1 : end]
        body = "\n\n".join(x.text for x in body_blocks)
        title = collapse_ws(b.text.splitlines()[0])
        sections.append((title, 1, None, b.page, body_blocks[-1].page if body_blocks else b.page, body))

    slices = _make_slices(sections, max_chars)
    return OutlineBuildResult(slices, "numbered", [])


def _page_chunks(extracted: ExtractedDocument, max_chars: int) -> OutlineBuildResult:
    by_page: dict[int, list[str]] = {}
    for b in extracted.blocks:
        by_page.setdefault(b.page, []).append(b.text)

    sections: list[tuple[str, int, str | None, int | None, int | None, str]] = []
    for page in range(1, extracted.page_count + 1):
        text = "\n\n".join(by_page.get(page, []))
        if not text.strip() and page > 1:
            continue
        title = f"Page {page}"
        sections.append((title, 1, None, page, page, text))

    if not sections:
        sections.append(("Document", 1, None, 1, extracted.page_count, extracted.full_text))

    slices = _make_slices(sections, max_chars)
    return OutlineBuildResult(slices, "page_chunks", [])
