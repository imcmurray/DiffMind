from __future__ import annotations

from collections import defaultdict

from diffmind.models.delta import ChangeItem, ChangeReport, NarrativeSection
from diffmind.models.memory import ImpactHint


def polish_report_offline(report: ChangeReport) -> ChangeReport:
    """Improve executive summary + narrative without LLM."""
    high = [c for c in report.changes if c.impact in (ImpactHint.CRITICAL, ImpactHint.HIGH)]
    medium = [c for c in report.changes if c.impact == ImpactHint.MEDIUM]

    bullets: list[str] = []
    for c in high[:8]:
        line = c.title
        if c.before and c.after:
            line += f" ({c.before} → {c.after})"
        bullets.append(line)

    if high:
        summary = (
            f"{len(report.changes)} change(s) detected; {len(high)} high-impact. "
            + " ".join(bullets[:3])
        )
    elif report.changes:
        summary = f"{len(report.changes)} change(s) detected (no critical/high facts)."
    else:
        summary = "No structural or fact-level changes detected."

    report.executive_summary = summary[:1600]

    groups: dict[str, list[ChangeItem]] = defaultdict(list)
    for c in report.changes:
        if c.change_class.value.startswith("fact_"):
            groups["Facts (numbers, dates, money)"].append(c)
        elif c.change_class.value.startswith("section_"):
            groups["Sections"].append(c)
        elif c.change_class.value == "semantic_shift":
            groups["Meaning shifts"].append(c)
        elif c.change_class.value.startswith("table_"):
            groups["Tables"].append(c)
        elif c.change_class.value.startswith("entity_"):
            groups["Entities"].append(c)
        else:
            groups["Other"].append(c)

    report.narrative_sections = [
        NarrativeSection(
            heading=h,
            bullets=[
                (
                    f"{c.title}"
                    + (f": {c.before} → {c.after}" if c.before or c.after else "")
                    + (f" — {c.why_it_matters}" if c.why_it_matters else "")
                )
                for c in items
            ],
        )
        for h, items in groups.items()
    ]
    return report
