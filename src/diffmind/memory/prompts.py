from __future__ import annotations

from pathlib import Path

def _load(name: str, fallback: str) -> str:
    candidates = [
        Path(__file__).resolve().parent.parent / "prompts" / name,  # packaged
        Path(__file__).resolve().parents[3] / "prompts" / name,  # repo root
    ]
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
    return fallback.strip()


MEMORY_EXTRACT_SYSTEM = _load(
    "memory_extract_system.md",
    """You are DiffMind Memory Builder. Output JSON only matching the schema.
Never invent numbers/dates/money. Echo candidate_key in fact_updates.""",
)

COMPARE_SYSTEM = _load(
    "compare_system.md",
    """You are DiffMind Comparator. Output JSON only. Detect semantic_shift and
section_modified. Do not invent fact values.""",
)

REPORT_SYSTEM = _load(
    "report_system.md",
    """You are DiffMind Report Writer. Output JSON with executive_summary and
narrative_sections. Do not invent changes.""",
)
