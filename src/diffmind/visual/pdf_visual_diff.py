"""Visual PDF diffs for judge calendars — paired OLD|NEW snippets with callouts.

Each change is a *scene*:
  - removed: red box on previous calendar + gap callout on updated calendar
  - added:   green box on updated calendar + insertion arrow on previous calendar
  - changed: amber on both sides

Images are cropped around the change + nearby hearings (context), not full pages.

Page elements are classified into layers (see page_layers.py):
  content | structure | template | decoration
Only **content** drives hearing scenes; **template** chrome is meta-only.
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
from diffmind.visual.page_layers import (
    FOOTER_ZONE,
    HEADER_ZONE,
    LayerDiff,
    PageRole,
    build_layer_snapshot,
    classify_line,
    diff_layers,
    is_template_line,
    is_time_line,
)

# Re-export for tests / callers that imported from this module
_CASE_RE = re.compile(r"\b\d{2}-\d{3,6}\b")
_HEADER_ZONE = HEADER_ZONE
_FOOTER_ZONE = FOOTER_ZONE


@dataclass
class TextLine:
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    y_mid: float
    role: PageRole = PageRole.UNKNOWN


@dataclass
class EntryUnit:
    page: int
    lines: list[TextLine]
    text: str
    fingerprint: str
    bbox: tuple[float, float, float, float]
    role: PageRole = PageRole.CONTENT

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
    layers: dict = field(default_factory=dict)  # LayerDiff.to_dict()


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
    return is_time_line(text)


def extract_lines(
    pdf_path: Path,
    *,
    max_pages: int = 100,
    content_only: bool = False,
) -> list[TextLine]:
    """Extract text lines with page-element roles.

    By default keeps **all** layers (template/structure/content/decoration) so
    callers can run layered compare. Pass content_only=True to skip chrome.
    """
    lines: list[TextLine] = []
    doc = fitz.open(pdf_path)
    try:
        n = min(doc.page_count, max_pages)
        for pi in range(n):
            page = doc[pi]
            page_h = float(page.rect.height) or 792.0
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
                    y_mid = (y0 + y1) / 2
                    role = classify_line(text, y_mid=y_mid, page_height=page_h)
                    if content_only and role != PageRole.CONTENT:
                        continue
                    lines.append(
                        TextLine(
                            page=pi,
                            text=text,
                            bbox=(x0, y0, x1, y1),
                            y_mid=y_mid,
                            role=role,
                        )
                    )
    finally:
        doc.close()
    return lines


def lines_for_role(lines: list[TextLine], *roles: PageRole) -> list[TextLine]:
    want = set(roles)
    return [L for L in lines if L.role in want]


def _content_lines(
    chunk: list[TextLine],
    *,
    page_height: float | None = None,
) -> list[TextLine]:
    """Keep only content-role lines inside a hearing chunk."""
    kept: list[TextLine] = []
    for L in chunk:
        role = L.role
        if role == PageRole.UNKNOWN:
            role = classify_line(L.text, y_mid=L.y_mid, page_height=page_height)
        if role != PageRole.CONTENT:
            continue
        kept.append(L)
    return kept if kept else []


def _primary_case(text: str) -> str | None:
    """First docket number in reading order — identity for calendar hearings."""
    found = _CASE_RE.findall(text or "")
    return found[0] if found else None


def _is_hearing_start(line: TextLine) -> bool:
    """True when this line begins a new hearing block.

    Court calendars often stack many matters at the same clock time:
      01:30 PM  25-24897  Victoria Ekstrom
      …
      01:30 PM  23-21941  Opulent Vacations
    We must split on each of those rows, not only on a change of clock time.
    """
    t = (line.text or "").strip()
    if not t:
        return False
    if _is_time_line(t):
        return True
    # Case id near the start of the line (header row), not buried in "related document(s):57"
    m = _CASE_RE.search(t)
    if not m:
        return False
    if m.start() > 24:
        return False
    if re.search(r"(?i)related\s+document", t):
        return False
    # Prefer lines that look like "25-24897  Name" / "25-24897 Name"
    after = t[m.end() :].strip()
    if after and (after[0].isalpha() or after[0] in "—–-"):
        return True
    # Bare case number alone on a line (name on next line)
    if not after or len(after) < 3:
        return True
    return False


def _make_entry(
    page: int,
    chunk: list[TextLine],
    *,
    page_height: float | None = None,
) -> EntryUnit | None:
    content = _content_lines(chunk, page_height=page_height)
    if not content:
        return None
    text = "\n".join(L.text for L in content)
    bbox = _union_bbox([L.bbox for L in content])
    cases = _CASE_RE.findall(text)
    times = [L.text.strip() for L in content if _is_time_line(L.text)]
    # Fingerprint is docket-primary so multi-slot reordering still matches
    primary = cases[0] if cases else None
    if primary:
        fp = normalize_text(" | ".join([primary] + times[:1] + [text[:160]]))
    elif times:
        fp = normalize_text(" | ".join(times + [text[:160]]))
    else:
        fp = normalize_text(text)
    return EntryUnit(
        page=page,
        lines=content,
        text=text,
        fingerprint=fp,
        bbox=bbox,
        role=PageRole.CONTENT,
    )


def _split_chunk_on_hearing_starts(chunk: list[TextLine]) -> list[list[TextLine]]:
    """Split a line run into one chunk per hearing start."""
    if not chunk:
        return []
    starts = [i for i, L in enumerate(chunk) if _is_hearing_start(L)]
    if not starts:
        return [chunk]
    # Leading preamble (rare) attaches to first hearing
    if starts[0] != 0:
        starts = [0] + starts
    out: list[list[TextLine]] = []
    for si, start in enumerate(starts):
        end = starts[si + 1] if si + 1 < len(starts) else len(chunk)
        sub = chunk[start:end]
        if sub:
            out.append(sub)
    return out


def cluster_entries(lines: list[TextLine], *, page_height: float | None = None) -> list[EntryUnit]:
    """Cluster **content** lines into one EntryUnit per hearing (docket-aware)."""
    if not lines:
        return []
    by_page: dict[int, list[TextLine]] = {}
    for ln in lines:
        role = ln.role
        if role == PageRole.UNKNOWN:
            role = classify_line(ln.text, y_mid=ln.y_mid, page_height=page_height)
            ln.role = role
        if role != PageRole.CONTENT:
            continue
        by_page.setdefault(ln.page, []).append(ln)

    entries: list[EntryUnit] = []
    max_h = min(220.0, (page_height or 800) * 0.28)
    ph = page_height

    for page, page_lines in sorted(by_page.items()):
        page_lines = sorted(page_lines, key=lambda L: (L.y_mid, L.bbox[0]))
        if not page_lines:
            continue

        # Primary split: each hearing start (time row and/or docket header)
        raw_chunks = _split_chunk_on_hearing_starts(page_lines)
        page_ents: list[EntryUnit] = []
        for chunk in raw_chunks:
            e = _make_entry(page, chunk, page_height=ph)
            if e is not None:
                page_ents.append(e)

        # Safety: still-too-tall blocks → re-split on inner hearing starts / pack
        for e in page_ents:
            h = e.bbox[3] - e.bbox[1]
            n_cases = len(set(_CASE_RE.findall(e.text)))
            if h <= max_h and n_cases <= 1:
                entries.append(e)
                continue
            # Multiple dockets glued together — split again on starts inside the entry
            inner = _split_chunk_on_hearing_starts(e.lines)
            if len(inner) > 1:
                for sub in inner:
                    se = _make_entry(page, sub, page_height=ph)
                    if se is not None and (se.bbox[3] - se.bbox[1]) <= max_h * 1.2:
                        entries.append(se)
                    elif se is not None:
                        # last resort: pack
                        pack = max(3, len(se.lines) // 2)
                        for i in range(0, len(se.lines), pack):
                            pe = _make_entry(page, se.lines[i : i + pack], page_height=ph)
                            if pe:
                                entries.append(pe)
            else:
                pack = max(3, len(e.lines) // 3)
                for i in range(0, len(e.lines), pack):
                    pe = _make_entry(page, e.lines[i : i + pack], page_height=ph)
                    if pe:
                        entries.append(pe)
    return entries


def match_entries(
    old_e: list[EntryUnit],
    new_e: list[EntryUnit],
    *,
    min_score: float = 0.82,
) -> tuple[list[tuple[EntryUnit, EntryUnit, float]], list[EntryUnit], list[EntryUnit]]:
    """Pair hearings. Docket numbers never fuzzy-cross; primary case is 1:1 first."""
    used_old: set[int] = set()
    used_new: set[int] = set()
    pairs: list[tuple[EntryUnit, EntryUnit, float]] = []

    # Phase 1 — exact primary docket match (handles multi-hearing same clock time)
    old_by_primary: dict[str, list[int]] = {}
    for i, o in enumerate(old_e):
        pc = _primary_case(o.text)
        if pc:
            old_by_primary.setdefault(pc, []).append(i)
    new_by_primary: dict[str, list[int]] = {}
    for j, n in enumerate(new_e):
        pc = _primary_case(n.text)
        if pc:
            new_by_primary.setdefault(pc, []).append(j)

    for case, old_idxs in old_by_primary.items():
        new_idxs = new_by_primary.get(case) or []
        # Pair in document order when the same docket appears multiple times
        for k, i in enumerate(old_idxs):
            if i in used_old:
                continue
            if k >= len(new_idxs):
                break
            j = new_idxs[k]
            if j in used_new:
                # find next free new with same primary
                j = next((jj for jj in new_idxs if jj not in used_new), None)
                if j is None:
                    break
            o, n = old_e[i], new_e[j]
            body = fuzz.token_set_ratio(o.fingerprint, n.fingerprint) / 100.0
            sc = 1.0 if o.fingerprint == n.fingerprint else max(0.92, body)
            used_old.add(i)
            used_new.add(j)
            pairs.append((o, n, sc))

    # Phase 2 — fuzzy for remainder (no docket conflict)
    scores: list[tuple[float, int, int]] = []
    for i, o in enumerate(old_e):
        if i in used_old:
            continue
        oc = o.cases
        for j, n in enumerate(new_e):
            if j in used_new:
                continue
            nc = n.cases
            if oc and nc and not (oc & nc):
                continue  # hard rule: disjoint dockets never match
            if oc and nc and (oc & nc):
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
    *,
    max_band_h: float = 22.0,
) -> tuple[float, float, float, float]:
    """Thin horizontal band where an entry was inserted/removed.

    Never fills the whole gap between distant neighbors (that painted a green
    wash over half the page and looked like the hearing already existed).
    """
    x0 = 40.0
    x1 = 560.0
    if page_rect:
        x0 = page_rect[0] + 20
        x1 = page_rect[2] - 20

    def _thin(y_center: float) -> tuple[float, float, float, float]:
        half = max_band_h / 2
        return (x0, y_center - half, x1, y_center + half)

    if prev and nxt:
        gap_top = prev.bbox[3] + 2
        gap_bot = nxt.bbox[1] - 2
        if gap_bot > gap_top + max_band_h:
            # Large gap: pin a thin band just above the following hearing
            return _thin(nxt.bbox[1] - max_band_h / 2 - 2)
        mid = (gap_top + max(gap_bot, gap_top + 12)) / 2
        return _thin(mid)
    if prev:
        return (x0, prev.bbox[3] + 2, x1, prev.bbox[3] + 2 + max_band_h)
    if nxt:
        return (x0, max(0.0, nxt.bbox[1] - max_band_h - 2), x1, nxt.bbox[1] - 2)
    if fallback:
        return _thin(fallback.bbox[1])
    return (x0, 200, x1, 200 + max_band_h)


def _entry_label(e: EntryUnit) -> str:
    cases = _CASE_RE.findall(e.text)
    times = [L.text.strip() for L in e.lines if _is_time_line(L.text)]
    bits = times[:1] + cases[:1]
    if bits:
        return " ".join(bits)
    return collapse_ws(e.text)[:48]


def _party_hint(e: EntryUnit) -> str | None:
    """Best-effort party/name line for human captions."""
    for L in e.lines[:6]:
        t = L.text.strip()
        if not t:
            continue
        if re.search(r"(?i)^(moving|matter|comment|trustee|ch\s*\d|stricken)", t):
            continue
        # "01:30 PM  25-24897  Name…" or "25-24897  Name"
        m = _CASE_RE.search(t)
        if m:
            rest = t[m.end() :].strip(" —–-\t")
            if rest and re.search(r"[A-Za-z]{2,}", rest) and len(rest) < 60:
                return collapse_ws(rest)
            continue
        if _is_time_line(t):
            continue
        if re.search(r"[A-Za-z]{2,}", t) and len(t) < 55 and not t.endswith(":"):
            return collapse_ws(t)
    return None


def _field_line(text: str, key: str) -> str | None:
    """Pull 'Comment: …' / 'Matter: …' style field bodies."""
    for line in (text or "").splitlines():
        m = re.match(rf"(?i)^\s*{re.escape(key)}\s*:\s*(.+)\s*$", line.strip())
        if m:
            return collapse_ws(m.group(1))
    # Inline
    m = re.search(rf"(?i)\b{re.escape(key)}\s*:\s*(.+?)(?:\n|$)", text or "")
    if m:
        return collapse_ws(m.group(1))[:200]
    return None


def _has_stricken(text: str) -> bool:
    return bool(re.search(r"(?i)stricken", text or ""))


def describe_hearing_change(old: EntryUnit, new: EntryUnit) -> tuple[str, str, list[str]]:
    """Plain-language caption for a matched pair that differs.

    Returns (headline, detail, bullets) for the UI — help the user *see* the delta.
    """
    label = _entry_label(new) or _entry_label(old)
    party = _party_hint(new) or _party_hint(old)
    who = f"{label}" + (f" · {party}" if party else "")

    bullets: list[str] = []
    # Field-level
    for key, nice in (
        ("Comment", "Comment"),
        ("Matter", "Matter"),
        ("Moving", "Moving"),
        ("Trustee", "Trustee"),
    ):
        a, b = _field_line(old.text, key), _field_line(new.text, key)
        if a is None and b is None:
            continue
        if (a or "") != (b or ""):
            if a and b:
                bullets.append(f"{nice}: “{a[:80]}” → “{b[:80]}”")
            elif b and not a:
                bullets.append(f"{nice} added: “{b[:90]}”")
            else:
                bullets.append(f"{nice} removed: “{(a or '')[:90]}”")

    old_s, new_s = _has_stricken(old.text), _has_stricken(new.text)
    if old_s != new_s:
        if new_s and not old_s:
            bullets.append("Marked stricken on updated calendar")
        elif old_s and not new_s:
            bullets.append("Stricken marking cleared on updated calendar")
        else:
            bullets.append("Stricken / reschedule wording changed")

    # Time slot shift
    ot = [L.text.strip() for L in old.lines if _is_time_line(L.text)]
    nt = [L.text.strip() for L in new.lines if _is_time_line(L.text)]
    if ot and nt and ot[0].casefold() != nt[0].casefold():
        bullets.append(f"Time: {ot[0]} → {nt[0]}")

    if not bullets:
        # Generic line-level diff
        from diffmind.util.diff_snip import compact_text_diff

        hunks = compact_text_diff(old.text, new.text, max_hunks=3, max_chars_per_side=120)
        for h in hunks:
            if h.kind == "changed" and h.before and h.after:
                bullets.append(f"Text: “{h.before[:70]}” → “{h.after[:70]}”")
            elif h.kind == "added" and h.after:
                bullets.append(f"Added text: “{h.after[:90]}”")
            elif h.kind == "removed" and h.before:
                bullets.append(f"Removed text: “{h.before[:90]}”")

    if not bullets:
        bullets.append("Wording or layout of this hearing differs")

    # Headline prioritizes the most user-relevant signal
    head_bit = bullets[0]
    if head_bit.lower().startswith("comment"):
        headline = f"Comment changed · {who}"
    elif "stricken" in head_bit.lower():
        headline = f"Stricken status · {who}"
    elif head_bit.lower().startswith("time"):
        headline = f"Time changed · {who}"
    elif head_bit.lower().startswith("matter"):
        headline = f"Matter changed · {who}"
    else:
        headline = f"Text changed · {who}"

    detail = "; ".join(bullets[:4])
    return headline, detail, bullets[:6]


def _is_hearing_entry(e: EntryUnit) -> bool:
    """True for docket/hearing content units (never template/structure)."""
    if e.role not in (PageRole.CONTENT, PageRole.UNKNOWN):
        return False
    if e.cases:
        return True
    if any(_is_time_line(L.text) for L in e.lines):
        return True
    return False


def _bbox_ok(bb: tuple[float, float, float, float], max_h: float = 280.0) -> bool:
    return (bb[3] - bb[1]) <= max_h and (bb[2] - bb[0]) > 5


def _one_neighbor_context(
    entry: EntryUnit,
    all_entries: list[EntryUnit],
    *,
    max_h: float = 90.0,
) -> list[Highlight]:
    """At most one neighbor for orientation — keeps crops tight."""
    prev, nxt = _neighbors(entry, all_entries)
    # Prefer the closer neighbor by vertical gap
    candidates: list[EntryUnit] = []
    if prev and _bbox_ok(prev.bbox, max_h):
        candidates.append(prev)
    if nxt and _bbox_ok(nxt.bbox, max_h):
        candidates.append(nxt)
    if not candidates:
        return []
    if len(candidates) == 1:
        pick = candidates[0]
    else:
        d_prev = abs(entry.bbox[1] - prev.bbox[3]) if prev else 1e9
        d_nxt = abs(nxt.bbox[1] - entry.bbox[3]) if nxt else 1e9
        pick = prev if d_prev <= d_nxt else nxt
    return [Highlight(page=pick.page, bbox=pick.bbox, kind="context", label="")]


@dataclass
class ChangeScene:
    scene_id: str
    kind: str  # added | removed | changed
    label: str
    callout: str
    detail: str = ""
    bullets: list[str] = field(default_factory=list)
    old_page: int | None = None
    new_page: int | None = None
    old_highlights: list[Highlight] = field(default_factory=list)
    new_highlights: list[Highlight] = field(default_factory=list)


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
        # Same text after normalize? skip (fingerprint path already covers most)
        if normalize_text(o.text) == normalize_text(n_ent.text):
            stats["unchanged"] += 1
            continue
        stats["changed"] += 1

        label = _entry_label(n_ent) or _entry_label(o)
        headline, detail, bullets = describe_hearing_change(o, n_ent)
        sid = f"sc{n}"
        n += 1
        # Tight: primary highlight + at most one neighbor each side
        old_hl = [Highlight(page=o.page, bbox=o.bbox, kind="changed", label=label)]
        new_hl = [Highlight(page=n_ent.page, bbox=n_ent.bbox, kind="changed", label=label)]
        old_ctx = _one_neighbor_context(o, old_entries)
        new_ctx = _one_neighbor_context(n_ent, new_entries)
        old_hl.extend(old_ctx)
        new_hl.extend(new_ctx)
        stats["context"] += len(old_ctx) + len(new_ctx)
        scenes.append(
            ChangeScene(
                scene_id=sid,
                kind="changed",
                label=label,
                callout=headline,
                detail=detail,
                bullets=bullets,
                old_page=o.page,
                new_page=n_ent.page,
                old_highlights=old_hl,
                new_highlights=new_hl,
            )
        )

    for o in un_old:
        if not _bbox_ok(o.bbox) or not _is_hearing_entry(o):
            continue
        pc = _primary_case(o.text)
        if pc and any(pc in n.cases for n in new_entries):
            continue  # false remove — docket still present on new
        stats["removed"] += 1
        label = _entry_label(o)
        party = _party_hint(o)
        who = f"{label}" + (f" · {party}" if party else "")

        sid = f"sc{n}"
        n += 1
        prev_o, next_o = _neighbors(o, old_entries)
        prev_n = _find_match_for(prev_o, new_entries) if prev_o else None
        next_n = _find_match_for(next_o, new_entries) if next_o else None
        old_hl = [Highlight(page=o.page, bbox=o.bbox, kind="removed", label=label)]
        old_hl.extend(_one_neighbor_context(o, old_entries))
        new_hl: list[Highlight] = []
        gap_page = (prev_n or next_n or o).page if (prev_n or next_n) else o.page
        if prev_n or next_n:
            band = _insertion_band(prev_n, next_n, page_rect, fallback=prev_n or next_n)
            new_hl.append(
                Highlight(
                    page=gap_page,
                    bbox=band,
                    kind="removed_here",
                    label=f"Was here · {label}",
                )
            )
            # Single context neighbor on the gap side
            ctx_src = next_n or prev_n
            if ctx_src and _bbox_ok(ctx_src.bbox, 90):
                new_hl.append(
                    Highlight(page=ctx_src.page, bbox=ctx_src.bbox, kind="context", label="")
                )
        else:
            band = _insertion_band(None, None, page_rect, fallback=o)
            new_hl.append(
                Highlight(page=o.page, bbox=band, kind="removed_here", label=f"Was here · {label}")
            )

        scenes.append(
            ChangeScene(
                scene_id=sid,
                kind="removed",
                label=label,
                callout=f"Removed · {who}",
                detail="Present on previous calendar; not on updated calendar",
                bullets=["Hearing no longer appears on the updated calendar"],
                old_page=o.page,
                new_page=gap_page,
                old_highlights=old_hl,
                new_highlights=new_hl,
            )
        )

    for n_ent in un_new:
        if not _bbox_ok(n_ent.bbox) or not _is_hearing_entry(n_ent):
            continue
        pc = _primary_case(n_ent.text)
        if pc and any(pc in o.cases for o in old_entries):
            continue
        stats["added"] += 1
        label = _entry_label(n_ent)
        party = _party_hint(n_ent)
        who = f"{label}" + (f" · {party}" if party else "")

        sid = f"sc{n}"
        n += 1
        prev_n, next_n = _neighbors(n_ent, new_entries)
        prev_o = _find_match_for(prev_n, old_entries) if prev_n else None
        next_o = _find_match_for(next_n, old_entries) if next_n else None
        new_hl = [Highlight(page=n_ent.page, bbox=n_ent.bbox, kind="added", label=label)]
        new_hl.extend(_one_neighbor_context(n_ent, new_entries))
        old_hl: list[Highlight] = []
        gap_page = (prev_o or next_o or n_ent).page if (prev_o or next_o) else n_ent.page
        if prev_o and next_o and prev_o.page != next_o.page:
            if abs(prev_o.page - n_ent.page) <= abs(next_o.page - n_ent.page):
                next_o = None
            else:
                prev_o = None
            gap_page = (prev_o or next_o or n_ent).page

        if prev_o or next_o:
            band = _insertion_band(prev_o, next_o, page_rect, fallback=prev_o or next_o)
            old_hl.append(
                Highlight(
                    page=gap_page,
                    bbox=band,
                    kind="insert_here",
                    label=f"Inserts here · {label}",
                )
            )
            ctx_src = next_o or prev_o
            if ctx_src and _bbox_ok(ctx_src.bbox, 90):
                old_hl.append(
                    Highlight(page=ctx_src.page, bbox=ctx_src.bbox, kind="context", label="")
                )
        else:
            band = _insertion_band(None, None, page_rect, fallback=n_ent)
            old_hl.append(
                Highlight(
                    page=n_ent.page,
                    bbox=band,
                    kind="insert_here",
                    label=f"Inserts here · {label}",
                )
            )

        scenes.append(
            ChangeScene(
                scene_id=sid,
                kind="added",
                label=label,
                callout=f"Added · {who}",
                detail="New on updated calendar; insert mark on previous",
                bullets=["Hearing appears on the updated calendar only"],
                old_page=gap_page,
                new_page=n_ent.page,
                old_highlights=old_hl,
                new_highlights=new_hl,
            )
        )

    # User-facing order: removals, additions, text changes; then page
    kind_order = {"removed": 0, "added": 1, "changed": 2}
    scenes.sort(
        key=lambda s: (
            kind_order.get(s.kind, 9),
            s.old_page if s.old_page is not None else 999,
            s.new_page if s.new_page is not None else 999,
            s.label,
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


def _content_band(page: fitz.Page) -> fitz.Rect:
    """Page rectangle with header/footer chrome bands trimmed off."""
    r = page.rect
    h = float(r.height) or 1.0
    top = r.y0 + h * _HEADER_ZONE
    bot = r.y1 - h * _FOOTER_ZONE
    if bot <= top + 40:
        return r
    return fitz.Rect(r.x0, top, r.x1, bot)


def _clip_for(page: fitz.Page, highlights: list[Highlight], *, pad: float = 28.0) -> fitz.Rect:
    """Crop tight around the change, clamped to the content band (not page template)."""
    band = _content_band(page)
    if not highlights:
        return band
    # Prefer primary change/insert boxes; context only if it doesn't explode the crop
    primary = [
        h.bbox
        for h in highlights
        if h.kind in ("changed", "added", "removed", "insert_here", "removed_here")
    ]
    context = [h.bbox for h in highlights if h.kind == "context"]
    boxes = primary or [h.bbox for h in highlights]
    x0, y0, x1, y1 = _union_bbox(boxes)
    # Optionally include one nearby context if still small
    if context:
        cx0, cy0, cx1, cy1 = _union_bbox(context)
        trial = _union_bbox([(x0, y0, x1, y1), (cx0, cy0, cx1, cy1)])
        if (trial[3] - trial[1]) <= 200:
            x0, y0, x1, y1 = trial
    y0 = max(y0, band.y0)
    y1 = min(y1, band.y1)
    if y1 <= y0:
        y0, y1 = band.y0, min(band.y1, band.y0 + 120)
    r = fitz.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad) & band
    # Hard cap: never more than ~35% of page height
    max_h = page.rect.height * 0.35
    if r.height > max_h and primary:
        x0, y0, x1, y1 = _union_bbox(primary)
        y0 = max(y0, band.y0)
        y1 = min(y1, band.y1)
        r = fitz.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad) & band
    if r.y1 > band.y1:
        r = fitz.Rect(r.x0, r.y0, r.x1, band.y1)
    if r.y0 < band.y0:
        r = fitz.Rect(r.x0, band.y0, r.x1, r.y1)
    return r if r.get_area() > 100 else band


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

    # Full layered extract (template kept for meta, not for entry clustering)
    old_lines = extract_lines(old_pdf, max_pages=max_pages, content_only=False)
    new_lines = extract_lines(new_pdf, max_pages=max_pages, content_only=False)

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

    old_snap = build_layer_snapshot(old_lines, page_height=page_h)
    new_snap = build_layer_snapshot(new_lines, page_height=page_h)
    layer_diff: LayerDiff = diff_layers(old_snap, new_snap)
    layers_dict = layer_diff.to_dict()

    # Content-only clustering → hearing scenes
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
                "detail": sc.detail,
                "bullets": sc.bullets,
                "layer": "content",
                "old_page": (sc.old_page + 1) if sc.old_page is not None else None,
                "new_page": (sc.new_page + 1) if sc.new_page is not None else None,
                "old_url": f"{sc.scene_id}_old.png" if old_path.is_file() else None,
                "new_url": f"{sc.scene_id}_new.png" if new_path.is_file() else None,
            }
        )

    # Human summary: lead with what the user needs to act on
    parts: list[str] = []
    if stats["removed"]:
        parts.append(f"{stats['removed']} removed")
    if stats["added"]:
        parts.append(f"{stats['added']} added")
    if stats["changed"]:
        parts.append(f"{stats['changed']} text change{'s' if stats['changed'] != 1 else ''}")
    if not parts:
        summary = "No hearing changes to review"
    else:
        summary = " · ".join(parts) + " to review"
    if stats["unchanged"]:
        summary += f" ({stats['unchanged']} hearings unchanged)"
    if layer_diff.template_only_delta:
        summary += " · print chrome differs (ignored on cards)"
    elif layer_diff.template_changed:
        summary += " · print chrome also differs (ignored on cards)"

    manifest = {
        "compare_id": compare_id,
        "summary": summary,
        "stats": stats,
        "layers": layers_dict,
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
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return VisualDiffResult(
        compare_id=compare_id,
        pages=pages,
        summary=summary,
        entry_stats=stats,
        scenes=scene_meta,
        layers=layers_dict,
    )
