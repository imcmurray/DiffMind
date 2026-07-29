from __future__ import annotations

import re

from diffmind.models.memory import FactType
from diffmind.util.hashing import context_fingerprint
from diffmind.util.text import collapse_ws, context_window


def normalize_money(raw: str) -> str:
    s = raw.replace("$", "").replace(",", "").strip()
    try:
        return f"{float(s):.2f}".rstrip("0").rstrip(".") if "." in s else str(int(float(s)))
    except ValueError:
        return re.sub(r"[^\d.]", "", s)


def normalize_percent(raw: str) -> str:
    s = raw.replace("%", "").strip()
    try:
        return str(float(s)).rstrip("0").rstrip(".") if "." in s else str(int(float(s)))
    except ValueError:
        return s


def normalize_duration(raw: str) -> tuple[str, str | None]:
    m = re.match(r"(\d+(?:\.\d+)?)\s*(days?|weeks?|months?|years?|hours?)", raw, re.I)
    if not m:
        return collapse_ws(raw).casefold(), None
    num, unit = m.group(1), m.group(2).lower()
    # singularize unit
    if unit.endswith("s"):
        unit = unit[:-1]
    try:
        n = float(num)
        num_s = str(int(n)) if n == int(n) else str(n)
    except ValueError:
        num_s = num
    return f"{num_s} {unit}", unit


def normalize_number(raw: str) -> str:
    s = raw.replace(",", "").strip()
    try:
        n = float(s)
        return str(int(n)) if n == int(n) else str(n)
    except ValueError:
        return s


def make_fact_key(
    fact_type: FactType,
    value_raw: str,
    body: str,
    span_start: int,
    span_end: int,
    value_normalized: str | None = None,
) -> tuple[str, str, str]:
    """Return (fact_key, context_hash_full16, context_snippet)."""
    ctx = context_window(body, span_start, span_end, pad=48)
    cfp = context_fingerprint(ctx)
    ctx_hash = context_fingerprint(ctx)  # 12 hex; also store as context_hash field uses 16 in design
    # design says context_hash = sha256[:16] — extend
    from diffmind.util.hashing import sha256_hex, normalize_text

    ctx_hash16 = sha256_hex(normalize_text(ctx))[:16]
    snippet = collapse_ws(ctx)[:200]

    if fact_type == FactType.MONEY:
        nv = value_normalized or normalize_money(value_raw)
    elif fact_type == FactType.PERCENT:
        nv = value_normalized or normalize_percent(value_raw)
    elif fact_type == FactType.DURATION:
        nv, _ = normalize_duration(value_raw)
    elif fact_type == FactType.NUMBER:
        nv = value_normalized or normalize_number(value_raw)
    elif fact_type == FactType.DATE:
        nv = (value_normalized or value_raw).casefold().strip()
    elif fact_type in (FactType.OBLIGATION, FactType.DEFINITION, FactType.OTHER):
        nv = "span"
    else:
        nv = (value_normalized or value_raw).casefold().strip()

    key = f"{fact_type.value}|{nv}|{cfp}"
    return key, ctx_hash16, snippet


def anchor_key(fact_type: FactType | str, context_hash_or_fp: str) -> str:
    ft = fact_type.value if isinstance(fact_type, FactType) else fact_type
    # anchor uses context fingerprint (12) — extract from fact_key if needed
    return f"{ft}|{context_hash_or_fp}"


def anchor_from_fact_key(fact_key: str) -> str | None:
    parts = fact_key.split("|")
    if len(parts) < 3:
        return None
    # type|value|cfp
    return f"{parts[0]}|{parts[2]}"
