from __future__ import annotations

from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import ImpactHint


def merge_changes(stage12: list[ChangeItem], semantic: list[ChangeItem]) -> list[ChangeItem]:
    """Stage 1–2 authoritative for fact values; semantic adds shifts + why_it_matters."""
    out = list(stage12)
    # index for narrative attach
    by_related: dict[str, ChangeItem] = {}
    for c in out:
        for rid in c.related_ids:
            by_related[rid] = c
        if c.before:
            by_related[f"before:{c.before}"] = c

    for s in semantic:
        if s.change_class == ChangeClass.FACT_CHANGED and s.related_ids:
            attached = False
            for rid in s.related_ids:
                if rid in by_related:
                    target = by_related[rid]
                    if s.why_it_matters:
                        if target.why_it_matters:
                            target.why_it_matters = target.why_it_matters + " " + s.why_it_matters
                        else:
                            target.why_it_matters = s.why_it_matters
                    attached = True
                    break
            if attached:
                continue
            # do not invent new fact values from LLM alone
            continue

        # dedupe section_modified / semantic_shift on same pair
        dup = False
        for existing in out:
            if (
                existing.section_old == s.section_old
                and existing.section_new == s.section_new
                and existing.change_class in (
                    ChangeClass.SECTION_MODIFIED,
                    ChangeClass.SEMANTIC_SHIFT,
                )
                and s.change_class in (
                    ChangeClass.SECTION_MODIFIED,
                    ChangeClass.SEMANTIC_SHIFT,
                )
            ):
                # keep higher impact / semantic_shift preferred
                if s.change_class == ChangeClass.SEMANTIC_SHIFT:
                    existing.change_class = ChangeClass.SEMANTIC_SHIFT
                if _impact_rank(s.impact) < _impact_rank(existing.impact):
                    existing.impact = s.impact
                if s.why_it_matters and not existing.why_it_matters:
                    existing.why_it_matters = s.why_it_matters
                if s.before and not existing.before:
                    existing.before = s.before
                if s.after and not existing.after:
                    existing.after = s.after
                dup = True
                break
        if not dup:
            out.append(s)
    return out


def _impact_rank(i: ImpactHint) -> int:
    order = {
        ImpactHint.CRITICAL: 0,
        ImpactHint.HIGH: 1,
        ImpactHint.MEDIUM: 2,
        ImpactHint.LOW: 3,
        ImpactHint.UNKNOWN: 4,
    }
    return order.get(i, 9)
