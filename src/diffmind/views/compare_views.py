"""Review-oriented compare presentations (not generic viewers).

Primary modes:
  1. brief     — decision brief: impact-ordered story + evidence hooks
  2. tour      — attention path: one delta at a time
  3. sameless  — continuous document of only what differs

Evidence peek (optional dual-page / crop) is attached to items, not a peer mode.
Legacy keys change_list / dual_reader / outline_map remain for compatibility.
"""

from __future__ import annotations

import re
from typing import Any

from diffmind.compare.align import align_sections
from diffmind.models.delta import ChangeClass, ChangeReport
from diffmind.models.memory import DocumentMemory, ImpactHint, SectionMemory
from diffmind.util.text import with_section_heading

_DATE_RE = re.compile(
    r"\b(?:\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|"
    r"\d{4}-\d{2}-\d{2})\b",
    re.I,
)
_MONEY_RE = re.compile(r"\$\s*[\d,]+(?:\.\d{2})?|\b\d+(?:\.\d+)?\s*(?:USD|dollars?)\b", re.I)
_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*(?:AM|PM)?\b", re.I)
_PCT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*%")


def _kind_from_class(cc: ChangeClass | str) -> str:
    s = cc.value if isinstance(cc, ChangeClass) else str(cc)
    if "added" in s:
        return "added"
    if "removed" in s:
        return "removed"
    return "changed"


def _category(cc: ChangeClass | str) -> str:
    s = (cc.value if isinstance(cc, ChangeClass) else str(cc)).lower()
    if s.startswith("fact_"):
        return "fact"
    if s.startswith("section_"):
        return "section"
    if s.startswith("table_"):
        return "table"
    if s.startswith("entity_"):
        return "entity"
    if "semantic" in s:
        return "wording"
    return "other"


def _impact_rank(impact: str) -> int:
    return {"critical": 0, "high": 1, "medium": 2, "low": 3, "unknown": 4}.get(
        (impact or "unknown").lower(), 4
    )


def _impact_str(c) -> str:
    return c.impact.value if hasattr(c.impact, "value") else str(c.impact)


def _lenses_for_item(before: str | None, after: str | None, kind: str, title: str, desc: str) -> list[str]:
    blob = " ".join(filter(None, [before or "", after or "", title or "", desc or ""]))
    lenses = {kind}
    if _DATE_RE.search(blob) or _TIME_RE.search(blob):
        lenses.add("dates")
    if _MONEY_RE.search(blob):
        lenses.add("money")
    if _PCT_RE.search(blob):
        lenses.add("money")
    if kind == "added":
        lenses.add("added")
    if kind == "removed":
        lenses.add("removed")
    return sorted(lenses)


def _page_for_section(mem: DocumentMemory, sid: str | None) -> int | None:
    if not sid or sid not in mem.sections:
        return None
    return mem.sections[sid].page_start


def _section_body(mem: DocumentMemory, sid: str | None) -> str:
    if not sid or sid not in mem.sections:
        return ""
    sec = mem.sections[sid]
    return (sec.body_text or sec.text_preview or sec.summary or "").strip()


def _section_capture(mem: DocumentMemory, sid: str | None) -> str:
    """Heading + body for section evidence (title is part of the change)."""
    if not sid or sid not in mem.sections:
        return ""
    sec: SectionMemory = mem.sections[sid]
    body = (sec.body_text or sec.text_preview or sec.summary or "").strip()
    return with_section_heading(sec.title, body)


def _entity_by_name(mem: DocumentMemory, name: str | None):
    """Look up an entity by display name or normalized name."""
    if not name:
        return None
    key = name.casefold().strip()
    for e in mem.entity_index:
        if e.name_normalized == key or e.name.casefold().strip() == key:
            return e
    return None


def _page_for_entity(mem: DocumentMemory, name: str | None) -> int | None:
    """Resolve first page where an entity appears (via its section_ids)."""
    ent = _entity_by_name(mem, name)
    if not ent:
        return None
    for sid in ent.section_ids:
        page = _page_for_section(mem, sid)
        if page is not None:
            return page
    return None


def _normalize_items(
    report: ChangeReport,
    old: DocumentMemory,
    new: DocumentMemory,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for i, c in enumerate(report.changes, 1):
        kind = _kind_from_class(c.change_class)
        impact = _impact_str(c)
        before, after = c.before, c.after
        title = c.title or "Change"
        desc = c.description or ""
        why = c.why_it_matters
        section_old = c.section_old
        section_new = c.section_new
        old_page = _page_for_section(old, section_old)
        new_page = _page_for_section(new, section_new)

        # Entity add/remove often lack section_* on older reports — resolve from entity_index
        cat = _category(c.change_class)
        if cat == "entity":
            entity_name = desc or (
                title.split(":", 1)[-1].strip() if ":" in title else title
            )
            if kind == "added":
                if not after:
                    after = entity_name
                if new_page is None:
                    new_page = _page_for_entity(new, entity_name)
                if not section_new:
                    ent = _entity_by_name(new, entity_name)
                    if ent and ent.section_ids:
                        section_new = ent.section_ids[0]
                        if new_page is None:
                            new_page = _page_for_section(new, section_new)
            elif kind == "removed":
                if not before:
                    before = entity_name
                if old_page is None:
                    old_page = _page_for_entity(old, entity_name)
                if not section_old:
                    ent = _entity_by_name(old, entity_name)
                    if ent and ent.section_ids:
                        section_old = ent.section_ids[0]
                        if old_page is None:
                            old_page = _page_for_section(old, section_old)

        # Section add/remove: always prefer heading+body so After/Before and PDF
        # highlight include e.g. "5. Electronic Service", not only the body under it.
        if cat == "section" and kind == "added" and section_new:
            captured = _section_capture(new, section_new)
            if captured:
                after = captured
            elif not after:
                after = desc or None
        elif cat == "section" and kind == "removed" and section_old:
            captured = _section_capture(old, section_old)
            if captured:
                before = captured
            elif not before:
                before = desc or None
        else:
            # Backfill body text for other add/remove so proof panes aren't empty
            if kind == "removed" and not before:
                before = _section_body(old, section_old)[:1200] or desc or None
            if kind == "added" and not after:
                after = _section_body(new, section_new)[:1200] or desc or None

        # For pure removals there is no "after" section — don't invent a new page
        # from description. Optional: nearest context page for orientation.
        new_context_page = None
        old_context_page = None
        if kind == "removed" and new_page is None and new.meta.page_count:
            # Show same page number on updated if it exists (section gone from that area)
            if old_page and old_page <= new.meta.page_count:
                new_context_page = old_page
        if kind == "added" and old_page is None and old.meta.page_count:
            if new_page and new_page <= old.meta.page_count:
                old_context_page = new_page

        lenses = _lenses_for_item(before, after, kind, title, desc)
        if impact.lower() in ("high", "critical"):
            lenses = sorted(set(lenses) | {"high"})

        # One-line "claim" for the brief — avoid "Added — Section added: X: X body…"
        label = _core_label(title)
        if kind == "added":
            snip = _snippet_without_heading(after, label)
            if snip and snip.casefold() != label.casefold():
                claim = f"Added — {label}: {_short(snip, 120)}"
            else:
                claim = f"Added — {label}"
        elif kind == "removed":
            snip = _snippet_without_heading(before, label)
            if snip and snip.casefold() != label.casefold():
                claim = f"Removed — {label}: {_short(snip, 120)}"
            else:
                claim = f"Removed — {label}"
        elif before and after and before != after:
            claim = f"{label}: “{_short(before, 60)}” → “{_short(after, 60)}”"
        else:
            claim = label if not desc else f"{label} — {_short(desc, 100)}"

        items.append(
            {
                "id": c.change_id,
                "index": i,
                "kind": kind,
                "category": _category(c.change_class),
                "impact": impact,
                "impact_rank": _impact_rank(impact),
                "title": title,
                "claim": claim,
                "description": desc,
                "why_it_matters": why,
                "before": before,
                "after": after,
                "change_class": c.change_class.value
                if hasattr(c.change_class, "value")
                else str(c.change_class),
                "section_old": section_old,
                "section_new": section_new,
                "old_page": old_page,
                "new_page": new_page,
                # Orientation only when the section itself has no page on that side
                "old_context_page": old_context_page,
                "new_context_page": new_context_page,
                "confidence": c.confidence,
                "lenses": lenses,
                "reviewed": False,
            }
        )

    items.sort(key=lambda x: (x["impact_rank"], x["kind"] != "removed", x["index"]))
    # re-number after sort for tour order
    for i, it in enumerate(items, 1):
        it["step"] = i
    return items


def _short(s: str, n: int) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


# "Section added: Foo" / "Entity removed: Bar" → "Foo" / "Bar" (kind pill already says Added)
_TITLE_PREFIX_RE = re.compile(
    r"^(?:Section|Entity|Fact|Table)\s+"
    r"(?:added|removed|modified|renamed|reordered|changed|moved):\s*",
    re.I,
)


def _core_label(title: str) -> str:
    """Subject of the change without the 'Section added:' class prefix."""
    t = (title or "").strip()
    core = _TITLE_PREFIX_RE.sub("", t).strip()
    return core or t


def _snippet_without_heading(text: str | None, heading: str | None) -> str:
    """Drop a leading heading from capture text so claims don't repeat it."""
    t = (text or "").strip()
    if not t:
        return ""
    h = (heading or "").strip()
    if not h:
        return t
    if t.casefold().startswith(h.casefold()):
        return t[len(h) :].lstrip(" \n\r\t:.-–—").strip()
    lines = t.splitlines()
    if lines and lines[0].strip().casefold() == h.casefold():
        return "\n".join(lines[1:]).strip()
    return t


def build_brief(items: list[dict[str, Any]], report: ChangeReport) -> dict[str, Any]:
    """Decision brief: bottom line + impact-ordered claims with evidence hooks."""
    high = [it for it in items if it["impact"].lower() in ("high", "critical")]
    medium = [it for it in items if it["impact"].lower() == "medium"]
    low = [it for it in items if it["impact"].lower() in ("low", "unknown")]

    material = high + medium
    cosmetic = low

    if not items:
        bottom = "No material differences detected between these documents."
    elif len(high) == 0 and len(medium) == 0:
        bottom = f"{len(items)} difference(s), all low impact — likely wording or structure only."
    elif len(high) == 0:
        bottom = (
            f"{len(medium)} medium-impact change(s) to review; "
            f"{len(low)} lower-priority item(s)."
        )
    else:
        bottom = (
            f"{len(high)} high-impact change(s) that likely need attention; "
            f"{len(medium)} medium; {len(low)} lower priority."
        )

    def _row(it: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": it["id"],
            "step": it["step"],
            "kind": it["kind"],
            "impact": it["impact"],
            "claim": it["claim"],
            "title": it["title"],
            "why": it.get("why_it_matters") or it.get("description") or "",
            "before": it.get("before"),
            "after": it.get("after"),
            "old_page": it.get("old_page"),
            "new_page": it.get("new_page"),
            "lenses": it.get("lenses") or [],
            "has_evidence": bool(it.get("old_page") or it.get("new_page") or it.get("before") or it.get("after")),
        }

    return {
        "bottom_line": bottom,
        "executive_summary": report.executive_summary,
        "material": [_row(it) for it in material],
        "cosmetic": [_row(it) for it in cosmetic],
        "counts": {
            "total": len(items),
            "material": len(material),
            "cosmetic": len(cosmetic),
            "high": len(high),
            "medium": len(medium),
            "low": len(low),
        },
    }


def build_tour(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Attention path: ordered steps for sequential review."""
    steps = []
    for it in items:
        steps.append(
            {
                "id": it["id"],
                "step": it["step"],
                "total": len(items),
                "kind": it["kind"],
                "impact": it["impact"],
                "headline": it["claim"],
                "title": it["title"],
                "detail": it.get("description") or "",
                "why": it.get("why_it_matters") or "",
                "before": it.get("before"),
                "after": it.get("after"),
                "old_page": it.get("old_page"),
                "new_page": it.get("new_page"),
                "lenses": it.get("lenses") or [],
            }
        )
    return {
        "steps": steps,
        "total": len(steps),
        "hint": "One change at a time. Mark reviewed or skip — finish the path to complete review.",
    }


def build_sameless(
    old: DocumentMemory,
    new: DocumentMemory,
    report: ChangeReport,
    items: list[dict[str, Any]],
    *,
    align_min_score: float = 0.55,
) -> dict[str, Any]:
    """
    Continuous 'document of differences only'.

    Unchanged aligned sections collapse to a spacer; divergent units expand
    as − / + / ~ blocks in reading order.
    """
    alignment = align_sections(old, new, min_score=align_min_score)
    item_by_section: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        for sid in (it.get("section_old"), it.get("section_new")):
            if sid:
                item_by_section.setdefault(sid, []).append(it)

    blocks: list[dict[str, Any]] = []
    unchanged_run = 0
    unchanged_pages = 0

    def flush_unchanged() -> None:
        nonlocal unchanged_run, unchanged_pages
        if unchanged_run <= 0:
            return
        blocks.append(
            {
                "type": "spacer",
                "sections": unchanged_run,
                "label": (
                    f"··· {unchanged_run} section(s) unchanged"
                    + (f" (~{unchanged_pages} page refs)" if unchanged_pages else "")
                    + " ···"
                ),
            }
        )
        unchanged_run = 0
        unchanged_pages = 0

    for entry in alignment:
        if entry.match_type == "aligned" and entry.old_id and entry.new_id:
            os = old.sections.get(entry.old_id)
            ns = new.sections.get(entry.new_id)
            linked = []
            seen: set[str] = set()
            for sid in (entry.old_id, entry.new_id):
                for it in item_by_section.get(sid) or []:
                    if it["id"] not in seen:
                        seen.add(it["id"])
                        linked.append(it)
            same_digest = bool(os and ns and os.text_digest == ns.text_digest and not linked)
            if same_digest or (not linked and entry.score >= 0.98):
                unchanged_run += 1
                for sec in (os, ns):
                    if sec and sec.page_start:
                        unchanged_pages = max(unchanged_pages, 1)
                continue
            flush_unchanged()
            if linked:
                for it in linked:
                    blocks.append(
                        {
                            "type": "delta",
                            "kind": it["kind"],
                            "id": it["id"],
                            "title": it["title"],
                            "claim": it["claim"],
                            "before": it.get("before"),
                            "after": it.get("after"),
                            "old_page": it.get("old_page"),
                            "new_page": it.get("new_page"),
                            "impact": it["impact"],
                            "lenses": it.get("lenses") or [],
                            "section_title": (ns.title if ns else None)
                            or (os.title if os else None),
                        }
                    )
            else:
                # Aligned but text differs without discrete change items
                blocks.append(
                    {
                        "type": "delta",
                        "kind": "changed",
                        "id": f"sec_{entry.old_id}_{entry.new_id}",
                        "title": (ns.title if ns else None) or (os.title if os else "Section"),
                        "claim": f"Section wording differs: {(ns.title if ns else os.title if os else 'section')}",
                        "before": (os.body_text or os.text_preview or "")[:500] if os else "",
                        "after": (ns.body_text or ns.text_preview or "")[:500] if ns else "",
                        "old_page": os.page_start if os else None,
                        "new_page": ns.page_start if ns else None,
                        "impact": "medium",
                        "lenses": ["changed"],
                        "section_title": (ns.title if ns else None) or (os.title if os else None),
                    }
                )
        elif entry.match_type == "removed" and entry.old_id:
            flush_unchanged()
            os = old.sections.get(entry.old_id)
            blocks.append(
                {
                    "type": "delta",
                    "kind": "removed",
                    "id": f"rm_{entry.old_id}",
                    "title": os.title if os else entry.old_id,
                    "claim": f"Removed section: {os.title if os else entry.old_id}",
                    "before": (os.body_text or os.text_preview or "")[:600] if os else "",
                    "after": None,
                    "old_page": os.page_start if os else None,
                    "new_page": None,
                    "impact": "high",
                    "lenses": ["removed"],
                    "section_title": os.title if os else None,
                }
            )
        elif entry.match_type == "added" and entry.new_id:
            flush_unchanged()
            ns = new.sections.get(entry.new_id)
            blocks.append(
                {
                    "type": "delta",
                    "kind": "added",
                    "id": f"add_{entry.new_id}",
                    "title": ns.title if ns else entry.new_id,
                    "claim": f"Added section: {ns.title if ns else entry.new_id}",
                    "before": None,
                    "after": (ns.body_text or ns.text_preview or "")[:600] if ns else "",
                    "old_page": None,
                    "new_page": ns.page_start if ns else None,
                    "impact": "high",
                    "lenses": ["added"],
                    "section_title": ns.title if ns else None,
                }
            )

    flush_unchanged()

    # If alignment produced nothing useful, fall back to item stream
    if not any(b.get("type") == "delta" for b in blocks) and items:
        blocks = []
        for it in items:
            blocks.append(
                {
                    "type": "delta",
                    "kind": it["kind"],
                    "id": it["id"],
                    "title": it["title"],
                    "claim": it["claim"],
                    "before": it.get("before"),
                    "after": it.get("after"),
                    "old_page": it.get("old_page"),
                    "new_page": it.get("new_page"),
                    "impact": it["impact"],
                    "lenses": it.get("lenses") or [],
                    "section_title": None,
                }
            )

    delta_n = sum(1 for b in blocks if b.get("type") == "delta")
    spacer_n = sum(1 for b in blocks if b.get("type") == "spacer")
    return {
        "blocks": blocks,
        "counts": {"deltas": delta_n, "spacers": spacer_n},
        "hint": "Only differences are shown. Unchanged stretches collapse to a thin spacer.",
    }


def build_evidence(
    old: DocumentMemory,
    new: DocumentMemory,
    items: list[dict[str, Any]],
    *,
    old_memory_id: str,
    new_memory_id: str | None,
    has_old_pdf: bool,
    has_new_pdf: bool,
    visual: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Peek support: page anchors + optional visual crops (not a primary mode)."""
    anchors = []
    for it in items:
        anchors.append(
            {
                "id": it["id"],
                "kind": it["kind"],
                "title": it["title"],
                "claim": it["claim"],
                "old_page": it.get("old_page"),
                "new_page": it.get("new_page"),
                "before": it.get("before"),
                "after": it.get("after"),
            }
        )
    if visual and visual.get("scenes"):
        for sc in visual["scenes"]:
            anchors.append(
                {
                    "id": sc.get("scene_id"),
                    "kind": sc.get("kind") or "changed",
                    "title": sc.get("callout") or sc.get("label") or "Visual",
                    "claim": sc.get("detail") or sc.get("callout") or "",
                    "old_page": sc.get("old_page"),
                    "new_page": sc.get("new_page"),
                    "old_url": sc.get("old_url"),
                    "new_url": sc.get("new_url"),
                    "before": None,
                    "after": None,
                }
            )
    return {
        "old_memory_id": old_memory_id,
        "new_memory_id": new_memory_id or new.meta.memory_id,
        "old_page_count": old.meta.page_count,
        "new_page_count": new.meta.page_count,
        "has_old_pdf": has_old_pdf,
        "has_new_pdf": has_new_pdf,
        "old_title": old.profile.title,
        "new_title": new.profile.title,
        "anchors": anchors,
    }


def _available_lenses(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for it in items:
        for lens in it.get("lenses") or []:
            counts[lens] = counts.get(lens, 0) + 1
    order = ["high", "dates", "money", "added", "removed", "changed", "fact", "section"]
    # also any others
    for k in counts:
        if k not in order:
            order.append(k)
    out = []
    for k in order:
        if k in counts:
            out.append({"id": k, "label": k.replace("_", " ").title(), "count": counts[k]})
    return out


def build_change_list(report: ChangeReport) -> dict[str, Any]:
    """Legacy checklist shape (compat)."""
    items = []
    for i, c in enumerate(report.changes, 1):
        kind = _kind_from_class(c.change_class)
        items.append(
            {
                "id": c.change_id,
                "index": i,
                "kind": kind,
                "category": _category(c.change_class),
                "impact": _impact_str(c),
                "title": c.title,
                "description": c.description,
                "why_it_matters": c.why_it_matters,
                "before": c.before,
                "after": c.after,
                "change_class": c.change_class.value
                if hasattr(c.change_class, "value")
                else str(c.change_class),
                "section_old": c.section_old,
                "section_new": c.section_new,
                "confidence": c.confidence,
            }
        )
    by_kind = {"added": 0, "removed": 0, "changed": 0}
    for it in items:
        by_kind[it["kind"]] = by_kind.get(it["kind"], 0) + 1
    return {
        "summary": report.executive_summary,
        "counts": {
            "total": len(items),
            **by_kind,
            "unchanged_sections": report.unchanged_section_count,
        },
        "items": items,
    }


def build_outline_map(
    old: DocumentMemory,
    new: DocumentMemory,
    report: ChangeReport,
    *,
    align_min_score: float = 0.55,
) -> dict[str, Any]:
    """Legacy outline (compat) — still useful as secondary index."""
    alignment = align_sections(old, new, min_score=align_min_score)
    sec_status: dict[str, str] = {}
    rank = {"same": 0, "changed": 1, "added": 2, "removed": 2}

    def bump(sid: str | None, st: str) -> None:
        if not sid:
            return
        cur = sec_status.get(sid, "same")
        if rank.get(st, 0) >= rank.get(cur, 0):
            sec_status[sid] = st

    by_section: dict[str, list[dict[str, Any]]] = {}
    for c in report.changes:
        kind = _kind_from_class(c.change_class)
        cc = c.change_class.value if hasattr(c.change_class, "value") else str(c.change_class)
        if cc == "section_added":
            bump(c.section_new, "added")
        elif cc == "section_removed":
            bump(c.section_old, "removed")
        else:
            bump(c.section_old, "changed")
            bump(c.section_new, "changed")
        for sid in (c.section_old, c.section_new):
            if sid:
                by_section.setdefault(sid, []).append(
                    {
                        "id": c.change_id,
                        "title": c.title,
                        "kind": kind,
                        "before": c.before,
                        "after": c.after,
                        "description": c.description,
                        "impact": _impact_str(c),
                    }
                )

    nodes: list[dict[str, Any]] = []
    counts = {"same": 0, "changed": 0, "added": 0, "removed": 0}
    for entry in alignment:
        if entry.match_type == "aligned" and entry.old_id and entry.new_id:
            os, ns = old.sections.get(entry.old_id), new.sections.get(entry.new_id)
            st = "same"
            if by_section.get(entry.old_id) or by_section.get(entry.new_id):
                st = "changed"
            counts[st] += 1
            linked = (by_section.get(entry.old_id) or []) + (by_section.get(entry.new_id) or [])
            seen: set[str] = set()
            uniq = []
            for ch in linked:
                if ch["id"] not in seen:
                    seen.add(ch["id"])
                    uniq.append(ch)
            nodes.append(
                {
                    "status": st,
                    "score": round(entry.score, 3),
                    "old_id": entry.old_id,
                    "new_id": entry.new_id,
                    "title": (ns.title if ns else None) or (os.title if os else entry.old_id),
                    "title_old": os.title if os else None,
                    "title_new": ns.title if ns else None,
                    "page_old": os.page_start if os else None,
                    "page_new": ns.page_start if ns else None,
                    "level": (ns.level if ns else None) or (os.level if os else 1),
                    "changes": uniq,
                    "preview_old": (os.text_preview or os.summary or "")[:240] if os else "",
                    "preview_new": (ns.text_preview or ns.summary or "")[:240] if ns else "",
                }
            )
        elif entry.match_type == "removed" and entry.old_id:
            os = old.sections.get(entry.old_id)
            counts["removed"] += 1
            nodes.append(
                {
                    "status": "removed",
                    "score": 0.0,
                    "old_id": entry.old_id,
                    "new_id": None,
                    "title": os.title if os else entry.old_id,
                    "title_old": os.title if os else None,
                    "title_new": None,
                    "page_old": os.page_start if os else None,
                    "page_new": None,
                    "level": os.level if os else 1,
                    "changes": by_section.get(entry.old_id) or [],
                    "preview_old": (os.text_preview or os.summary or "")[:240] if os else "",
                    "preview_new": "",
                }
            )
        elif entry.match_type == "added" and entry.new_id:
            ns = new.sections.get(entry.new_id)
            counts["added"] += 1
            nodes.append(
                {
                    "status": "added",
                    "score": 0.0,
                    "old_id": None,
                    "new_id": entry.new_id,
                    "title": ns.title if ns else entry.new_id,
                    "title_old": None,
                    "title_new": ns.title if ns else None,
                    "page_old": None,
                    "page_new": ns.page_start if ns else None,
                    "level": ns.level if ns else 1,
                    "changes": by_section.get(entry.new_id) or [],
                    "preview_old": "",
                    "preview_new": (ns.text_preview or ns.summary or "")[:240] if ns else "",
                }
            )

    def sort_key(n: dict[str, Any]) -> tuple:
        pri = {"removed": 0, "added": 1, "changed": 2, "same": 3}.get(n["status"], 9)
        page = n.get("page_old") or n.get("page_new") or 999
        return (pri if n["status"] != "same" else 3, page, n.get("title") or "")

    return {
        "counts": counts,
        "nodes": sorted(nodes, key=sort_key),
        "nodes_document_order": sorted(
            nodes,
            key=lambda n: (
                n.get("page_old") or n.get("page_new") or 999,
                n.get("level") or 1,
                n.get("title") or "",
            ),
        ),
        "old_title": old.profile.title,
        "new_title": new.profile.title,
    }


def build_compare_views(
    old: DocumentMemory,
    new: DocumentMemory,
    report: ChangeReport,
    *,
    old_memory_id: str,
    new_memory_id: str | None = None,
    has_old_pdf: bool = False,
    has_new_pdf: bool = False,
    visual: dict[str, Any] | None = None,
    align_min_score: float = 0.55,
) -> dict[str, Any]:
    """Assemble review modes + evidence peek + legacy keys."""
    items = _normalize_items(report, old, new)
    new_mid = new_memory_id or new.meta.memory_id
    evidence = build_evidence(
        old,
        new,
        items,
        old_memory_id=old_memory_id,
        new_memory_id=new_mid,
        has_old_pdf=has_old_pdf,
        has_new_pdf=has_new_pdf,
        visual=visual,
    )
    brief = build_brief(items, report)
    tour = build_tour(items)
    sameless = build_sameless(
        old, new, report, items, align_min_score=align_min_score
    )

    return {
        # Primary review modes
        "brief": brief,
        "tour": tour,
        "sameless": sameless,
        "lenses": _available_lenses(items),
        "evidence": evidence,
        # Legacy / secondary
        "change_list": build_change_list(report),
        "dual_reader": {
            **evidence,
            "anchor_count": len(evidence.get("anchors") or []),
        },
        "outline_map": build_outline_map(
            old, new, report, align_min_score=align_min_score
        ),
    }
