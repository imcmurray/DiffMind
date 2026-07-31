"""Page element layers: template vs structure vs content vs decoration.

Court PDFs mix *what changed in the calendar* with *how the page was printed*.
This module classifies every text line into a role so compare/visual can:

- drive hearing cards only from **content**
- report print chrome under **template** (meta, not a CHANGED hearing)
- use **structure** for layout alignment only
- ignore **decoration**

Diff policy by role:
  content     → primary semantic + visual scenes
  structure   → hash/align; surface only if labels change
  template    → production meta (Printed for, Page N of M, …)
  decoration  → ignore
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from diffmind.util.hashing import normalize_text, sha256_hex
from diffmind.util.text import collapse_ws

# Geometric chrome bands (fraction of page height)
HEADER_ZONE = 0.07
FOOTER_ZONE = 0.10

_TIME_RE = re.compile(r"^\s*\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?\s*$")
_TIME_LINE = re.compile(r"^\s*\d{1,2}:\d{2}\s*(?:AM|PM)", re.I)
_CASE_RE = re.compile(r"\b\d{2}-\d{3,6}\b")

_TEMPLATE_LINE = re.compile(
    r"(?i)"
    r"(?:^|\b)(?:"
    r"page\s+\d+\s+of\s+\d+"
    r"|printed\s+for\b"
    r"|current\s+as\s+of\b"
    r"|parameters?\s*:"
    r"|show\s+stricken"
    r"|show\s+watermark"
    r"|u\.s\.\s*bankruptcy\s+court"
    r"|district\s+of\s+utah"
    r"|passcode\b"
    r"|meeting\s+id\b"
    r"|zoomgov\b"
    r"|honorable\s+\w"
    r"|anticipated\s+hearings?\b"
    r"|confidential(?:\s+—|\s+-|\s*$)"
    r"|do\s+not\s+file"
    r"|generated\s+(?:on|at)\b"
    r"|report\s+id\s*:"
    r"|run\s+date\s*:"
    r")"
)

# Column headers / section banners — not hearing body
_STRUCTURE_LINE = re.compile(
    r"(?i)^(?:"
    r"time(?:\s*/\s*case)?|"
    r"case(?:\s*(?:no\.?|#|number))?|"
    r"party|parties|debtor|creditor|"
    r"hearing\s*type|matter\s*type|"
    r"chapter\s+\d+\s*(?:cases?)?|"
    r"session\s+\d+|"
    r"calendar\s+date|"
    r"docket\s*(?:no\.?|#)?|"
    r"judge(?:'s)?\s+calendar|"
    r"division\s+\w+"
    r")\s*:?\s*$"
)

# Hearing-body field markers (content even without a case # on that line)
_CONTENT_HINT = re.compile(
    r"(?i)\b(?:"
    r"moving|matter|comment|trustee|stricken|reschedul|"
    r"continued|objection|motion|hearing|trial|confirmation|"
    r"related\s+document|ch\s*\d+|chapter\s+\d+"
    r")\b"
)

# Named template fields we surface in meta diffs
_FIELD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("printed_for", re.compile(r"(?i)printed\s+for\s*[:\-]?\s*(.+)$")),
    ("current_as_of", re.compile(r"(?i)current\s+as\s+of\s*[:\-]?\s*(.+)$")),
    ("page_of", re.compile(r"(?i)page\s+(\d+)\s+of\s+(\d+)")),
    ("parameters", re.compile(r"(?i)parameters?\s*:\s*(.+)$")),
    ("run_date", re.compile(r"(?i)(?:run\s+date|generated\s+(?:on|at))\s*[:\-]?\s*(.+)$")),
]


class PageRole(str, Enum):
    TEMPLATE = "template"
    STRUCTURE = "structure"
    CONTENT = "content"
    DECORATION = "decoration"
    UNKNOWN = "unknown"


def is_time_line(text: str) -> bool:
    t = (text or "").strip()
    return bool(_TIME_RE.match(t) or _TIME_LINE.match(t))


def has_case_id(text: str) -> bool:
    return bool(_CASE_RE.search(text or ""))


def classify_line(
    text: str,
    *,
    y_mid: float | None = None,
    page_height: float | None = None,
) -> PageRole:
    """Assign a page-element role to one text line.

    Priority: content anchors (docket/time) beat template geometry, so a hearing
    that sits low on the last page is never mislabeled as footer chrome.
    """
    t = (text or "").strip()
    if not t:
        return PageRole.DECORATION

    # --- Explicit template phrases first ---
    # (e.g. "Parameters: Show Stricken" must not become CONTENT via "stricken")
    if _TEMPLATE_LINE.search(t):
        return PageRole.TEMPLATE

    # --- Content anchors always beat geometry ---
    if has_case_id(t) or is_time_line(t):
        return PageRole.CONTENT
    if _CONTENT_HINT.search(t):
        return PageRole.CONTENT

    # --- Structure (column headers, banners) ---
    if _STRUCTURE_LINE.match(t):
        return PageRole.STRUCTURE

    # --- Geometric chrome bands ---
    if y_mid is not None and page_height and page_height > 0:
        rel = y_mid / page_height
        short = len(t) < 90
        in_footer = rel >= (1.0 - FOOTER_ZONE)
        in_header = rel <= HEADER_ZONE

        if in_footer and short:
            # Lone page numbers, bare stamps, leftover footer tokens
            if re.fullmatch(r"\d{1,3}", t) or not _CONTENT_HINT.search(t):
                return PageRole.TEMPLATE
        if in_header and short:
            if re.search(r"(?i)\b(?:judge|division|courtroom|session|calendar)\b", t):
                return PageRole.TEMPLATE
            if len(t.split()) <= 6 and not _CONTENT_HINT.search(t):
                return PageRole.STRUCTURE if _STRUCTURE_LINE.match(t) else PageRole.TEMPLATE

    # Decorative rules / bullets alone
    if re.fullmatch(r"[\-–—_=·•\s]{2,}", t):
        return PageRole.DECORATION

    # Default: body text is content (safer for hearing prose)
    return PageRole.CONTENT


def is_template_line(
    text: str,
    *,
    y_mid: float | None = None,
    page_height: float | None = None,
) -> bool:
    """Back-compat helper: True when the line is page chrome, not hearing body."""
    role = classify_line(text, y_mid=y_mid, page_height=page_height)
    return role in (PageRole.TEMPLATE, PageRole.DECORATION)


@dataclass
class LayerSnapshot:
    """Normalized view of one PDF side, split by page-element role."""

    role_counts: dict[str, int] = field(default_factory=dict)
    content_line_count: int = 0
    template_line_count: int = 0
    structure_line_count: int = 0
    decoration_line_count: int = 0

    # Stable hashes for whole-layer equality
    content_hash: str = ""
    structure_hash: str = ""
    template_hash: str = ""

    # Parsed template fields (for human-readable chrome diffs)
    template_fields: dict[str, str] = field(default_factory=dict)
    template_samples: list[str] = field(default_factory=list)
    structure_samples: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "role_counts": self.role_counts,
            "content_line_count": self.content_line_count,
            "template_line_count": self.template_line_count,
            "structure_line_count": self.structure_line_count,
            "decoration_line_count": self.decoration_line_count,
            "content_hash": self.content_hash,
            "structure_hash": self.structure_hash,
            "template_hash": self.template_hash,
            "template_fields": self.template_fields,
            "template_samples": self.template_samples[:12],
            "structure_samples": self.structure_samples[:8],
        }


@dataclass
class LayerDiff:
    """Compare policy outcomes for template / structure / content layers."""

    content_changed: bool = False
    structure_changed: bool = False
    template_changed: bool = False

    template_field_changes: list[dict[str, str]] = field(default_factory=list)
    template_only_delta: bool = False  # chrome moved, content hash same
    structure_notes: list[str] = field(default_factory=list)
    summary: str = ""

    old: LayerSnapshot | None = None
    new: LayerSnapshot | None = None

    def to_dict(self) -> dict:
        return {
            "content_changed": self.content_changed,
            "structure_changed": self.structure_changed,
            "template_changed": self.template_changed,
            "template_only_delta": self.template_only_delta,
            "template_field_changes": self.template_field_changes,
            "structure_notes": self.structure_notes,
            "summary": self.summary,
            "old": self.old.to_dict() if self.old else None,
            "new": self.new.to_dict() if self.new else None,
        }


def _parse_template_fields(texts: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for raw in texts:
        t = collapse_ws(raw)
        for key, pat in _FIELD_PATTERNS:
            m = pat.search(t)
            if not m:
                continue
            if key == "page_of":
                fields[key] = f"{m.group(1)} of {m.group(2)}"
            else:
                fields[key] = collapse_ws(m.group(1))
    return fields


def build_layer_snapshot(
    lines: list,  # TextLine-like: .text, .role optional, .y_mid, .page
    *,
    page_height: float | None = None,
) -> LayerSnapshot:
    """Build a LayerSnapshot from classified (or classifiable) lines."""
    by_role: dict[PageRole, list[str]] = {r: [] for r in PageRole}
    for ln in lines:
        text = getattr(ln, "text", "") or ""
        role = getattr(ln, "role", None)
        if role is None:
            role = classify_line(
                text,
                y_mid=getattr(ln, "y_mid", None),
                page_height=page_height,
            )
        elif isinstance(role, str):
            role = PageRole(role)
        by_role[role].append(text)

    def _hash(role: PageRole) -> str:
        blob = "\n".join(normalize_text(t) for t in by_role[role] if t.strip())
        return sha256_hex(blob)[:16] if blob else ""

    template_texts = by_role[PageRole.TEMPLATE]
    structure_texts = by_role[PageRole.STRUCTURE]
    content_texts = by_role[PageRole.CONTENT]

    counts = {r.value: len(by_role[r]) for r in PageRole}
    return LayerSnapshot(
        role_counts=counts,
        content_line_count=len(content_texts),
        template_line_count=len(template_texts),
        structure_line_count=len(structure_texts),
        decoration_line_count=len(by_role[PageRole.DECORATION]),
        content_hash=_hash(PageRole.CONTENT),
        structure_hash=_hash(PageRole.STRUCTURE),
        template_hash=_hash(PageRole.TEMPLATE),
        template_fields=_parse_template_fields(template_texts),
        template_samples=[collapse_ws(t)[:120] for t in template_texts[:12] if t.strip()],
        structure_samples=[collapse_ws(t)[:80] for t in structure_texts[:8] if t.strip()],
    )


def diff_layers(old: LayerSnapshot, new: LayerSnapshot) -> LayerDiff:
    """Apply per-role compare policy."""
    content_changed = bool(old.content_hash and new.content_hash and old.content_hash != new.content_hash)
    # Empty both → unchanged
    if not old.content_hash and not new.content_hash:
        content_changed = False
    elif old.content_hash != new.content_hash:
        content_changed = True

    structure_changed = old.structure_hash != new.structure_hash
    template_changed = old.template_hash != new.template_hash

    field_changes: list[dict[str, str]] = []
    keys = sorted(set(old.template_fields) | set(new.template_fields))
    for k in keys:
        a = old.template_fields.get(k, "")
        b = new.template_fields.get(k, "")
        if a != b:
            field_changes.append({"field": k, "before": a or "—", "after": b or "—"})

    # Template lines present but no named fields — still note hash change
    if template_changed and not field_changes:
        if old.template_samples or new.template_samples:
            field_changes.append(
                {
                    "field": "template_text",
                    "before": (old.template_samples[0] if old.template_samples else "—")[:80],
                    "after": (new.template_samples[0] if new.template_samples else "—")[:80],
                }
            )

    structure_notes: list[str] = []
    if structure_changed:
        structure_notes.append("Column headers / section banners differ between versions.")

    template_only = template_changed and not content_changed

    bits: list[str] = []
    if content_changed:
        bits.append("content differs")
    else:
        bits.append("content layer unchanged")
    if template_changed:
        n = len(field_changes) or 1
        bits.append(f"page chrome/template changed ({n} field(s))")
    if structure_changed:
        bits.append("structure labels changed")
    if template_only:
        bits.append("template-only delta (no content-layer hash change)")

    return LayerDiff(
        content_changed=content_changed,
        structure_changed=structure_changed,
        template_changed=template_changed,
        template_field_changes=field_changes,
        template_only_delta=template_only,
        structure_notes=structure_notes,
        summary="; ".join(bits),
        old=old,
        new=new,
    )
