"""Visual PDF diffs for judge calendars — paired OLD|NEW snippets with callouts.

Each change is a *scene*:
  - removed: red box on previous calendar + gap callout on updated calendar
  - added:   green box on updated calendar + insertion arrow on previous calendar
  - changed: amber on both sides

Images are cropped around the change + nearby hearings (context), not full pages.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF
from rapidfuzz import fuzz

from diffmind.util.hashing import normalize_text
from diffmind.util.text import collapse_ws

_TIME_RE = re.compile(r"^\s*\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?\s*$")
_TIME_LINE = re.compile(r"^\s*\d{1,2}:\d{2}\s*(?:AM|PM)", re.I)
_CASE_RE = re.compile(r"\b\d{2}-\d{3,6}\b")


@dataclass
class TextLine:
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    y_mid: float


@dataclass
class EntryUnit:
    page: int
    lines: list[TextLine]
    text: str
    fingerprint: str
    bbox: tuple[float, float, float, float]

    @property
    def cases(self) -> set[str]:
        return set(_CASE_RE.findall(self.text))


@dataclass
class Highlight:
    page: int
    bbox: tuple[float, float, float, float]
    kind: str  # removed|added|changed|context|insert_here|removed_here
    label: str = ""


@dataclass
class PageImage:
    page: int
    side: str
    path: str
    kind_counts: dict[str, int] = field(default_factory=dict)
    crop: bool = True
    labels: list[str] = field(default_factory=list)
    scene_id: str = ""
    scene_kind: str = ""
    callout: str = ""


@dataclass
class VisualDiffResult:
    compare_id: str
    pages: list[PageImage]
    summary: str
    entry_stats: dict[str, int]
    scenes: list[dict] = field(default_factory=list)


def _union_bbox(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _expand_bbox(
    b: tuple[float, float, float, float],
    *,
    pad: float = 3.0,
    page_rect: fitz.Rect | None = None,
) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad
    if page_rect is not None:
        x0 = max(page_rect.x0, x0)
        y0 = max(page_rect.y0, y0)
        x1 = min(page_rect.x1, x1)
        y1 = min(page_rect.y1, y1)
    return (x0, y0, x1, y1)


def _is_time_line(text: str) -> bool:
    t = text.strip()
    return bool(_TIME_RE.match(t) or _TIME_LINE.match(t))


def extract_lines(pdf_path: Path, *, max_pages: int = 100) -> list[TextLine]:
    lines: list[TextLine] = []
    doc = fitz.open(pdf_path)
    try:
        n = min(doc.page_count, max_pages)
        for pi in range(n):
            page = doc[pi]
            d = page.get_text("dict")
            for block in d.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    spans = line.get("spans") or []
                    parts = [s.get("text", "") for s in spans if s.get("text")]
                    text = "".join(parts).strip()
                    if not text:
                        continue
                    bb = line.get("bbox")
                    if not bb and spans:
                        boxes = [tuple(s["bbox"]) for s in spans if s.get("bbox")]
                        if boxes:
                            bb = _union_bbox(boxes)  # type: ignore[arg-type]
                    if not bb:
                        continue
                    x0, y0, x1, y1 = map(float, bb)
                    lines.append(
                        TextLine(page=pi, text=text, bbox=(x0, y0, x1, y1), y_mid=(y0 + y1) / 2)
                    )
    finally:
        doc.close()
    return lines


def _make_entry(page: int, chunk: list[TextLine]) -> EntryUnit:
    text = "\n".join(L.text for L in chunk)
    bbox = _union_bbox([L.bbox for L in chunk])
    fp = normalize_text(text)
    cases = _CASE_RE.findall(text)
    times = [L.text.strip() for L in chunk if _is_time_line(L.text)]
    if cases or times:
        fp = normalize_text(" | ".join(times + cases + [fp[:120]]))
    return EntryUnit(page=page, lines=chunk, text=text, fingerprint=fp, bbox=bbox)


def cluster_entries(lines: list[TextLine], *, page_height: float | None = None) -> list[EntryUnit]:
    if not lines:
        return []
    by_page: dict[int, list[TextLine]] = {}
    for ln in lines:
        by_page.setdefault(ln.page, []).append(ln)

    entries: list[EntryUnit] = []
    max_h = (page_height or 800) * 0.35

    for page, page_lines in sorted(by_page.items()):
        page_lines = sorted(page_lines, key=lambda L: (L.y_mid, L.bbox[0]))
        time_idxs = [i for i, L in enumerate(page_lines) if _is_time_line(L.text)]
        page_ents: list[EntryUnit] = []

        if len(time_idxs) >= 2:
            starts = time_idxs + [len(page_lines)]
            for si, start in enumerate(starts[:-1]):
                chunk = page_lines[start : starts[si + 1]]
                if chunk:
                    page_ents.append(_make_entry(page, chunk))
        else:
            heights = [L.bbox[3] - L.bbox[1] for L in page_lines]
            med_h = sorted(heights)[len(heights) // 2] if heights else 10.0
            gap_thresh = max(8.0, med_h * 1.75)
            chunk = [page_lines[0]]
            for prev, cur in zip(page_lines, page_lines[1:]):
                if cur.bbox[1] - prev.bbox[3] > gap_thresh:
                    page_ents.append(_make_entry(page, chunk))
                    chunk = [cur]
                else:
                    chunk.append(cur)
            if chunk:
                page_ents.append(_make_entry(page, chunk))

        for e in page_ents:
            h = e.bbox[3] - e.bbox[1]
            if h <= max_h or len(e.lines) < 8:
                entries.append(e)
                continue
            sub_times = [i for i, L in enumerate(e.lines) if _is_time_line(L.text)]
            if len(sub_times) >= 2:
                starts = sub_times + [len(e.lines)]
                for si, start in enumerate(starts[:-1]):
                    sub = e.lines[start : starts[si + 1]]
                    if sub:
                        entries.append(_make_entry(page, sub))
            else:
                pack = max(4, len(e.lines) // 3)
                for i in range(0, len(e.lines), pack):
                    sub = e.lines[i : i + pack]
                    if sub:
                        entries.append(_make_entry(page, sub))
    return entries


def match_entries(
    old_e: list[EntryUnit],
    new_e: list[EntryUnit],
    *,
    min_score: float = 0.82,
) -> tuple[list[tuple[EntryUnit, EntryUnit, float]], list[EntryUnit], list[EntryUnit]]:
    scores: list[tuple[float, int, int]] = []
    for i, o in enumerate(old_e):
        oc = o.cases
        for j, n in enumerate(new_e):
            nc = n.cases
            if oc and nc and not (oc & nc):
                continue
            if o.fingerprint == n.fingerprint:
                sc = 1.0
            elif oc and nc and (oc & nc):
                body = fuzz.token_set_ratio(o.fingerprint, n.fingerprint) / 100.0
                sc = max(0.9, body)
            else:
                sc = fuzz.token_set_ratio(o.fingerprint, n.fingerprint) / 100.0
                if sc < 0.90:
                    continue
            if o.page != n.page and abs(o.page - n.page) > 1:
                sc -= 0.1
            if sc >= min_score:
                scores.append((sc, i, j))

    scores.sort(reverse=True)
    used_old: set[int] = set()
    used_new: set[int] = set()
    pairs: list[tuple[EntryUnit, EntryUnit, float]] = []
    for sc, i, j in scores:
        if i in used_old or j in used_new:
            continue
        used_old.add(i)
        used_new.add(j)
        pairs.append((old_e[i], new_e[j], sc))

    un_old = [e for i, e in enumerate(old_e) if i not in used_old]
    un_new = [e for j, e in enumerate(new_e) if j not in used_new]
    return pairs, un_old, un_new


def _page_sorted(entries: list[EntryUnit], page: int) -> list[EntryUnit]:
    return sorted([e for e in entries if e.page == page], key=lambda e: e.bbox[1])


def _neighbors(entry: EntryUnit, all_entries: list[EntryUnit]) -> tuple[EntryUnit | None, EntryUnit | None]:
    page_ents = _page_sorted(all_entries, entry.page)
    try:
        idx = page_ents.index(entry)
    except ValueError:
        return None, None
    prev = page_ents[idx - 1] if idx > 0 else None
    nxt = page_ents[idx + 1] if idx + 1 < len(page_ents) else None
    return prev, nxt


def _find_match_for(entry: EntryUnit, pool: list[EntryUnit]) -> EntryUnit | None:
    """Find best counterpart of a neighbor entry on the other document."""
    if not entry:
        return None
    # Prefer same case numbers
    if entry.cases:
        for p in pool:
            if p.cases & entry.cases:
                return p
    best = None
    best_sc = 0.0
    for p in pool:
        sc = fuzz.token_set_ratio(entry.fingerprint, p.fingerprint) / 100.0
        if sc > best_sc:
            best_sc = sc
            best = p
    return best if best_sc >= 0.75 else None


def _insertion_band(
    prev: EntryUnit | None,
    nxt: EntryUnit | None,
    page_rect: tuple[float, float, float, float] | None,
    fallback: EntryUnit | None = None,
) -> tuple[float, float, float, float]:
    """Thin horizontal band where an entry was inserted/removed."""
    x0 = 40.0
    x1 = 560.0
    if page_rect:
        x0 = page_rect[0] + 20
        x1 = page_rect[2] - 20
    if prev and nxt:
        y0 = prev.bbox[3] + 2
        y1 = max(y0 + 14, nxt.bbox[1] - 2)
        if y1 - y0 < 12:
            mid = (prev.bbox[3] + nxt.bbox[1]) / 2
            y0, y1 = mid - 8, mid + 8
        return (x0, y0, x1, y1)
    if prev:
        return (x0, prev.bbox[3] + 2, x1, prev.bbox[3] + 18)
    if nxt:
        return (x0, max(0, nxt.bbox[1] - 18), x1, nxt.bbox[1] - 2)
    if fallback:
        y = fallback.bbox[1]
        return (x0, y - 10, x1, y + 10)
    return (x0, 200, x1, 218)


def _entry_label(e: EntryUnit) -> str:
    cases = _CASE_RE.findall(e.text)
    times = [L.text.strip() for L in e.lines if _is_time_line(L.text)]
    bits = times[:1] + cases[:1]
    if bits:
        return " ".join(bits)
    return collapse_ws(e.text)[:48]


_NOISE = re.compile(
    r"(?i)page\s+\d+\s+of\s+\d+|printed for|current as of|u\.s\.\s*bankruptcy|"
    r"district of utah|passcode|meeting id|zoomgov|honorable\s+"
)


def _is_hearing_entry(e: EntryUnit) -> bool:
    """True for docket/hearing blocks; false for headers/footers/noise."""
    if _NOISE.search(e.text) and not e.cases:
        return False
    if e.cases:
        return True
    if any(_is_time_line(L.text) for L in e.lines):
        return True
    return False


def _bbox_ok(bb: tuple[float, float, float, float], max_h: float = 280.0) -> bool:
    return (bb[3] - bb[1]) <= max_h and (bb[2] - bb[0]) > 5


@dataclass
class ChangeScene:
    scene_id: str
    kind: str  # added | removed | changed
    label: str
    callout: str
    old_page: int | None
    new_page: int | None
    old_highlights: list[Highlight]
    new_highlights: list[Highlight]


def build_scenes(
    old_entries: list[EntryUnit],
    new_entries: list[EntryUnit],
    *,
    page_rect: tuple[float, float, float, float] | None = None,
) -> tuple[list[ChangeScene], dict[str, int]]:
    pairs, un_old, un_new = match_entries(old_entries, new_entries)
    stats = {"removed": 0, "added": 0, "changed": 0, "unchanged": 0, "context": 0}
    scenes: list[ChangeScene] = []
    n = 0

    for o, n_ent, sc in pairs:
        if o.fingerprint == n_ent.fingerprint or sc >= 0.98:
            if _is_hearing_entry(o):
                stats["unchanged"] += 1
            continue
        if not (_bbox_ok(o.bbox) and _bbox_ok(n_ent.bbox)):
            continue
        if not (_is_hearing_entry(o) or _is_hearing_entry(n_ent)):
            continue
        stats["changed"] += 1

        label = _entry_label(n_ent) or _entry_label(o)
        sid = f"sc{n}"
        n += 1
        prev_o, next_o = _neighbors(o, old_entries)
        prev_n, next_n = _neighbors(n_ent, new_entries)
        old_hl = [Highlight(page=o.page, bbox=o.bbox, kind="changed", label=label)]
        new_hl = [Highlight(page=n_ent.page, bbox=n_ent.bbox, kind="changed", label=label)]
        for nb in (prev_o, next_o):
            if nb and _bbox_ok(nb.bbox, 160):
                old_hl.append(Highlight(page=nb.page, bbox=nb.bbox, kind="context", label=""))
                stats["context"] += 1
        for nb in (prev_n, next_n):
            if nb and _bbox_ok(nb.bbox, 160):
                new_hl.append(Highlight(page=nb.page, bbox=nb.bbox, kind="context", label=""))
                stats["context"] += 1
        scenes.append(
            ChangeScene(
                scene_id=sid,
                kind="changed",
                label=label,
                callout=f"Changed · {label}",
                old_page=o.page,
                new_page=n_ent.page,
                old_highlights=old_hl,
                new_highlights=new_hl,
            )
        )

    for o in un_old:
        if not _bbox_ok(o.bbox) or not _is_hearing_entry(o):
            continue
        stats["removed"] += 1
        label = _entry_label(o)

        sid = f"sc{n}"
        n += 1
        prev_o, next_o = _neighbors(o, old_entries)
        # Map neighbors onto NEW document so user sees where the gap is
        prev_n = _find_match_for(prev_o, new_entries) if prev_o else None
        next_n = _find_match_for(next_o, new_entries) if next_o else None
        old_hl = [Highlight(page=o.page, bbox=o.bbox, kind="removed", label=label)]
        for nb in (prev_o, next_o):
            if nb and _bbox_ok(nb.bbox, 160):
                old_hl.append(Highlight(page=nb.page, bbox=nb.bbox, kind="context", label=""))
        new_hl: list[Highlight] = []
        # page for gap: prefer matched neighbor page
        gap_page = (prev_n or next_n or o).page if (prev_n or next_n) else o.page
        if prev_n or next_n:
            band = _insertion_band(prev_n, next_n, page_rect, fallback=prev_n or next_n)
            new_hl.append(
                Highlight(
                    page=gap_page,
                    bbox=band,
                    kind="removed_here",
                    label=f"REMOVED → was {label}",
                )
            )
            for nb in (prev_n, next_n):
                if nb and _bbox_ok(nb.bbox, 160):
                    new_hl.append(Highlight(page=nb.page, bbox=nb.bbox, kind="context", label=""))
        else:
            # still show something on new: same page region as callout
            band = _insertion_band(None, None, page_rect, fallback=o)
            new_hl.append(
                Highlight(page=o.page, bbox=band, kind="removed_here", label=f"REMOVED → was {label}")
            )

        scenes.append(
            ChangeScene(
                scene_id=sid,
                kind="removed",
                label=label,
                callout=f"Removed from calendar · {label}",
                old_page=o.page,
                new_page=gap_page,
                old_highlights=old_hl,
                new_highlights=new_hl,
            )
        )

    for n_ent in un_new:
        if not _bbox_ok(n_ent.bbox) or not _is_hearing_entry(n_ent):
            continue
        stats["added"] += 1
        label = _entry_label(n_ent)

        sid = f"sc{n}"
        n += 1
        prev_n, next_n = _neighbors(n_ent, new_entries)
        prev_o = _find_match_for(prev_n, old_entries) if prev_n else None
        next_o = _find_match_for(next_n, old_entries) if next_n else None
        new_hl = [Highlight(page=n_ent.page, bbox=n_ent.bbox, kind="added", label=label)]
        for nb in (prev_n, next_n):
            if nb and _bbox_ok(nb.bbox, 160):
                new_hl.append(Highlight(page=nb.page, bbox=nb.bbox, kind="context", label=""))
        old_hl = []
        gap_page = (prev_o or next_o or n_ent).page if (prev_o or next_o) else n_ent.page
        if prev_o or next_o:
            band = _insertion_band(prev_o, next_o, page_rect, fallback=prev_o or next_o)
            old_hl.append(
                Highlight(
                    page=gap_page,
                    bbox=band,
                    kind="insert_here",
                    label=f"NEW → {label} inserts here",
                )
            )
            for nb in (prev_o, next_o):
                if nb and _bbox_ok(nb.bbox, 160):
                    old_hl.append(Highlight(page=nb.page, bbox=nb.bbox, kind="context", label=""))
        else:
            band = _insertion_band(None, None, page_rect, fallback=n_ent)
            old_hl.append(
                Highlight(
                    page=n_ent.page,
                    bbox=band,
                    kind="insert_here",
                    label=f"NEW → {label} inserts here",
                )
            )

        scenes.append(
            ChangeScene(
                scene_id=sid,
                kind="added",
                label=label,
                callout=f"Added to calendar · {label}",
                old_page=gap_page,
                new_page=n_ent.page,
                old_highlights=old_hl,
                new_highlights=new_hl,
            )
        )

    return scenes, stats


_COLORS = {
    "removed": (1.0, 0.25, 0.25),
    "added": (0.15, 0.85, 0.45),
    "changed": (1.0, 0.75, 0.15),
    "context": (0.45, 0.55, 0.75),
    "insert_here": (0.2, 0.9, 0.55),
    "removed_here": (1.0, 0.4, 0.35),
}


def _draw_highlights(page: fitz.Page, highlights: list[Highlight]) -> None:
    shape = page.new_shape()
    for h in highlights:
        color = _COLORS.get(h.kind, (0.5, 0.5, 0.5))
        if h.kind in ("insert_here", "removed_here"):
            # thick insertion/removal band
            rect = fitz.Rect(_expand_bbox(h.bbox, pad=1.0, page_rect=page.rect))
            # ensure minimum height for visibility
            if rect.height < 12:
                mid = (rect.y0 + rect.y1) / 2
                rect = fitz.Rect(rect.x0, mid - 7, rect.x1, mid + 7)
            shape.draw_rect(rect)
            shape.finish(
                color=color,
                fill=color,
                fill_opacity=0.35,
                width=2.5,
                stroke_opacity=1.0,
            )
            # arrow-ish chevrons via short lines
            y = (rect.y0 + rect.y1) / 2
            x_mid = (rect.x0 + rect.x1) / 2
            if h.kind == "insert_here":
                # arrow pointing down into the band from above? draw → markers
                shape.draw_line(fitz.Point(x_mid - 40, y - 10), fitz.Point(x_mid, y))
                shape.draw_line(fitz.Point(x_mid + 40, y - 10), fitz.Point(x_mid, y))
                shape.finish(color=color, width=2.0, stroke_opacity=1.0)
            else:
                shape.draw_line(fitz.Point(x_mid - 40, y + 10), fitz.Point(x_mid, y))
                shape.draw_line(fitz.Point(x_mid + 40, y + 10), fitz.Point(x_mid, y))
                shape.finish(color=color, width=2.0, stroke_opacity=1.0)
        else:
            rect = fitz.Rect(_expand_bbox(h.bbox, pad=3.0, page_rect=page.rect))
            fill_op = 0.07 if h.kind == "context" else 0.22
            stroke_w = 0.7 if h.kind == "context" else 2.0
            shape.draw_rect(rect)
            shape.finish(
                color=color,
                fill=color,
                fill_opacity=fill_op,
                width=stroke_w,
                stroke_opacity=0.4 if h.kind == "context" else 0.95,
            )
    shape.commit()

    # Callout text for insert/remove markers
    for h in highlights:
        if h.kind not in ("insert_here", "removed_here") or not h.label:
            continue
        rect = fitz.Rect(_expand_bbox(h.bbox, pad=1.0, page_rect=page.rect))
        # place label above the band
        label_rect = fitz.Rect(rect.x0, max(page.rect.y0, rect.y0 - 16), rect.x1, rect.y0 - 1)
        if label_rect.height < 10:
            label_rect = fitz.Rect(rect.x0, rect.y1 + 1, rect.x1, min(page.rect.y1, rect.y1 + 16))
        color = _COLORS[h.kind]
        page.insert_textbox(
            label_rect,
            h.label,
            fontsize=8,
            fontname="helv",
            color=color,
            align=fitz.TEXT_ALIGN_CENTER,
        )


def _clip_for(page: fitz.Page, highlights: list[Highlight], *, pad: float = 44.0) -> fitz.Rect:
    if not highlights:
        return page.rect
    boxes = [h.bbox for h in highlights if (h.bbox[3] - h.bbox[1]) < 200 or h.kind != "context"]
    if not boxes:
        boxes = [h.bbox for h in highlights]
    x0, y0, x1, y1 = _union_bbox(boxes)
    r = fitz.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad) & page.rect
    # keep clip reasonable
    if r.get_area() > page.rect.get_area() * 0.5:
        primary = [h.bbox for h in highlights if h.kind not in ("context",)]
        if primary:
            x0, y0, x1, y1 = _union_bbox(primary)
            r = fitz.Rect(x0 - pad, y0 - pad * 1.2, x1 + pad, y1 + pad * 1.2) & page.rect
    return r


def render_scene_side(
    pdf_path: Path,
    page_index: int,
    highlights: list[Highlight],
    out_path: Path,
    *,
    zoom: float = 2.2,
) -> None:
    doc = fitz.open(pdf_path)
    try:
        page = doc[page_index]
        tmp = fitz.open()
        tmp_page = tmp.new_page(width=page.rect.width, height=page.rect.height)
        tmp_page.show_pdf_page(tmp_page.rect, doc, page_index)
        _draw_highlights(tmp_page, highlights)
        clip = _clip_for(page, highlights)
        mat = fitz.Matrix(zoom, zoom)
        pix = tmp_page.get_pixmap(matrix=mat, clip=clip, alpha=False)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_path))
        tmp.close()
    finally:
        doc.close()


def build_visual_diff(
    old_pdf: Path | str,
    new_pdf: Path | str,
    out_dir: Path | str,
    *,
    include_context: bool = True,
    max_pages: int = 50,
    zoom: float = 2.2,
) -> VisualDiffResult:
    old_pdf = Path(old_pdf)
    new_pdf = Path(new_pdf)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    compare_id = out_dir.name or uuid.uuid4().hex[:12]

    old_lines = extract_lines(old_pdf, max_pages=max_pages)
    new_lines = extract_lines(new_pdf, max_pages=max_pages)

    page_h = 792.0
    page_rect = None
    try:
        d0 = fitz.open(old_pdf)
        if d0.page_count:
            page_h = float(d0[0].rect.height)
            r = d0[0].rect
            page_rect = (r.x0, r.y0, r.x1, r.y1)
        d0.close()
    except Exception:
        pass

    old_entries = cluster_entries(old_lines, page_height=page_h)
    new_entries = cluster_entries(new_lines, page_height=page_h)
    scenes, stats = build_scenes(old_entries, new_entries, page_rect=page_rect)

    if not include_context:
        for sc in scenes:
            sc.old_highlights = [h for h in sc.old_highlights if h.kind != "context"]
            sc.new_highlights = [h for h in sc.new_highlights if h.kind != "context"]

    pages: list[PageImage] = []
    scene_meta: list[dict] = []

    for sc in scenes:
        old_path = out_dir / f"{sc.scene_id}_old.png"
        new_path = out_dir / f"{sc.scene_id}_new.png"
        counts_old: dict[str, int] = {}
        counts_new: dict[str, int] = {}
        for h in sc.old_highlights:
            counts_old[h.kind] = counts_old.get(h.kind, 0) + 1
        for h in sc.new_highlights:
            counts_new[h.kind] = counts_new.get(h.kind, 0) + 1

        if sc.old_page is not None and sc.old_highlights:
            render_scene_side(old_pdf, sc.old_page, sc.old_highlights, old_path, zoom=zoom)
            pages.append(
                PageImage(
                    page=(sc.old_page or 0) + 1,
                    side="old",
                    path=str(old_path),
                    kind_counts=counts_old,
                    labels=[sc.callout],
                    scene_id=sc.scene_id,
                    scene_kind=sc.kind,
                    callout=sc.callout,
                )
            )
        if sc.new_page is not None and sc.new_highlights:
            render_scene_side(new_pdf, sc.new_page, sc.new_highlights, new_path, zoom=zoom)
            pages.append(
                PageImage(
                    page=(sc.new_page or 0) + 1,
                    side="new",
                    path=str(new_path),
                    kind_counts=counts_new,
                    labels=[sc.callout],
                    scene_id=sc.scene_id,
                    scene_kind=sc.kind,
                    callout=sc.callout,
                )
            )

        scene_meta.append(
            {
                "scene_id": sc.scene_id,
                "kind": sc.kind,
                "label": sc.label,
                "callout": sc.callout,
                "old_page": (sc.old_page + 1) if sc.old_page is not None else None,
                "new_page": (sc.new_page + 1) if sc.new_page is not None else None,
                "old_url": f"{sc.scene_id}_old.png" if old_path.is_file() else None,
                "new_url": f"{sc.scene_id}_new.png" if new_path.is_file() else None,
            }
        )

    bits = []
    if stats["removed"]:
        bits.append(f"{stats['removed']} removed")
    if stats["added"]:
        bits.append(f"{stats['added']} added")
    if stats["changed"]:
        bits.append(f"{stats['changed']} changed")
    if stats["unchanged"]:
        bits.append(f"{stats['unchanged']} unchanged")
    summary = "Calendar entry diff: " + (", ".join(bits) if bits else "no entry-level changes")

    (out_dir / "manifest.json").write_text(
        json.dumps(
            {
                "compare_id": compare_id,
                "summary": summary,
                "stats": stats,
                "scenes": scene_meta,
                "pages": [
                    {
                        "page": p.page,
                        "side": p.side,
                        "file": Path(p.path).name,
                        "kind_counts": p.kind_counts,
                        "scene_id": p.scene_id,
                        "scene_kind": p.scene_kind,
                        "callout": p.callout,
                        "labels": p.labels,
                    }
                    for p in pages
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return VisualDiffResult(
        compare_id=compare_id,
        pages=pages,
        summary=summary,
        entry_stats=stats,
        scenes=scene_meta,
    )
