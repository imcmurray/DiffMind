from __future__ import annotations

import re
from dataclasses import dataclass

from dateutil import parser as date_parser

from diffmind.memory.fact_identity import (
    make_fact_key,
    normalize_duration,
    normalize_money,
    normalize_number,
    normalize_percent,
)
from diffmind.models.memory import Fact, FactSource, FactType, ImpactHint
from diffmind.util.text import collapse_ws

# Patterns
_MONEY = re.compile(
    r"\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{2})?|\b\d{1,3}(?:,\d{3})*(?:\.\d{2})?\s*(?:USD|dollars?)\b",
    re.I,
)
_PERCENT = re.compile(r"\b\d+(?:\.\d+)?\s*%")
_DURATION = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(days?|weeks?|months?|years?|hours?)\b",
    re.I,
)
_DATE = re.compile(
    r"\b(?:"
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2}(?:,\s*\d{4})?"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}/\d{1,2}/\d{2,4}"
    r")\b",
    re.I,
)
_OBLIGATION = re.compile(
    r"(?i)\b(?:must|shall|required to|may not|is required|obligated to)\b[^.!?]{0,200}[.!?]?"
)


@dataclass
class FactCandidate:
    fact_type: FactType
    value_raw: str
    value_normalized: str | None
    unit: str | None
    span_start: int
    span_end: int
    fact_key: str
    context_hash: str
    context_snippet: str
    label: str
    impact_hint: ImpactHint = ImpactHint.UNKNOWN


def harvest_section(section_id: str, body: str, *, max_candidates: int = 40) -> list[FactCandidate]:
    body = body or ""
    found: list[FactCandidate] = []
    occupied: list[tuple[int, int]] = []

    def overlaps(a: int, b: int) -> bool:
        for x, y in occupied:
            if a < y and b > x:
                return True
        return False

    def add(
        ft: FactType,
        raw: str,
        start: int,
        end: int,
        nv: str | None = None,
        unit: str | None = None,
        label: str = "",
        impact: ImpactHint = ImpactHint.UNKNOWN,
    ) -> None:
        if overlaps(start, end) or len(found) >= max_candidates:
            return
        key, ch, snip = make_fact_key(ft, raw, body, start, end, nv)
        found.append(
            FactCandidate(
                fact_type=ft,
                value_raw=raw.strip(),
                value_normalized=nv,
                unit=unit,
                span_start=start,
                span_end=end,
                fact_key=key,
                context_hash=ch,
                context_snippet=snip,
                label=label or ft.value,
                impact_hint=impact,
            )
        )
        occupied.append((start, end))

    for m in _MONEY.finditer(body):
        raw = m.group(0)
        add(FactType.MONEY, raw, m.start(), m.end(), normalize_money(raw), None, "amount", ImpactHint.HIGH)

    for m in _PERCENT.finditer(body):
        raw = m.group(0)
        add(FactType.PERCENT, raw, m.start(), m.end(), normalize_percent(raw), "%", "percent", ImpactHint.MEDIUM)

    for m in _DURATION.finditer(body):
        raw = m.group(0)
        nv, unit = normalize_duration(raw)
        add(FactType.DURATION, raw, m.start(), m.end(), nv, unit, "duration", ImpactHint.HIGH)

    for m in _DATE.finditer(body):
        raw = m.group(0)
        nv = raw
        try:
            dt = date_parser.parse(raw, fuzzy=False, default=None)
            if dt:
                nv = dt.date().isoformat()
        except (ValueError, OverflowError, TypeError):
            nv = raw.casefold()
        add(FactType.DATE, raw, m.start(), m.end(), nv, None, "date", ImpactHint.HIGH)

    for m in _OBLIGATION.finditer(body):
        raw = collapse_ws(m.group(0))
        if len(raw) < 12:
            continue
        add(
            FactType.OBLIGATION,
            raw[:200],
            m.start(),
            m.end(),
            "span",
            None,
            "obligation",
            ImpactHint.HIGH,
        )

    # Remaining numbers near keywords
    _NUM_KW = re.compile(
        r"(?i)(?:fee|limit|maximum|minimum|cap|threshold|count|total)\s*[:=]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)"
    )
    for m in _NUM_KW.finditer(body):
        raw = m.group(1)
        add(
            FactType.NUMBER,
            raw,
            m.start(1),
            m.end(1),
            normalize_number(raw),
            None,
            "number",
            ImpactHint.MEDIUM,
        )

    return found[:max_candidates]


def candidates_to_facts(
    section_id: str,
    candidates: list[FactCandidate],
    *,
    id_prefix: str,
) -> list[Fact]:
    facts: list[Fact] = []
    for i, c in enumerate(candidates):
        facts.append(
            Fact(
                fact_id=f"{id_prefix}_{i}",
                fact_key=c.fact_key,
                fact_type=c.fact_type,
                label=c.label,
                value_raw=c.value_raw,
                value_normalized=c.value_normalized,
                unit=c.unit,
                section_id=section_id,
                context_snippet=c.context_snippet,
                context_hash=c.context_hash,
                impact_hint=c.impact_hint,
                source=FactSource.RULE,
                span_start=c.span_start,
                span_end=c.span_end,
            )
        )
    return facts
