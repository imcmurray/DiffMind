from __future__ import annotations

from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import ImpactHint

# Nested deltas that live *inside* a section add/remove and should not be
# separate review cards when the parent section event already covers them.
_NESTED_IN_SECTION_ADD = frozenset(
    {
        ChangeClass.ENTITY_ADDED,
        ChangeClass.TABLE_ADDED,
        ChangeClass.FACT_ADDED,
    }
)
_NESTED_IN_SECTION_REMOVE = frozenset(
    {
        ChangeClass.ENTITY_REMOVED,
        ChangeClass.TABLE_REMOVED,
        ChangeClass.FACT_REMOVED,
    }
)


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

    return collapse_section_scoped(out)


def collapse_section_scoped(changes: list[ChangeItem]) -> list[ChangeItem]:
    """One card per section-level event: fold nested entity/table/fact deltas in.

    Entities, tables and facts fold when they cite the section's own id. Only
    entities may also fold by name appearing in the section title.

    Example: SECTION_ADDED \"5. Electronic Service\" plus ENTITY_ADDED \"Electronic
    Service\" both describe the same insert — keep the section card only.
    """
    section_adds: dict[str, ChangeItem] = {}
    section_rems: dict[str, ChangeItem] = {}
    for c in changes:
        if c.change_class == ChangeClass.SECTION_ADDED and c.section_new:
            section_adds[c.section_new] = c
        elif c.change_class == ChangeClass.SECTION_REMOVED and c.section_old:
            section_rems[c.section_old] = c

    if not section_adds and not section_rems:
        return changes

    def _name_of(c: ChangeItem) -> str:
        # Entity titles look like "Entity added: Foo" — prefer description/after
        raw = (c.description or c.after or c.before or "").strip()
        if raw:
            return raw.casefold()
        if ":" in (c.title or ""):
            return c.title.split(":", 1)[-1].strip().casefold()
        return (c.title or "").casefold()

    def _title_of(c: ChangeItem) -> str:
        return (c.title or "").casefold()

    def _parent_add(c: ChangeItem) -> ChangeItem | None:
        # Strongest: nested change cites the same section id as a section add
        if c.section_new and c.section_new in section_adds:
            return section_adds[c.section_new]
        # Fallback (entities only): name appears in the section-add title
        # (e.g. entity "Electronic Service" + "Section added: 5. Electronic Service")
        if c.change_class is not ChangeClass.ENTITY_ADDED:
            return None
        name = _name_of(c)
        if len(name) < 4:
            return None
        for parent in section_adds.values():
            if name in _title_of(parent):
                return parent
        return None

    def _parent_rem(c: ChangeItem) -> ChangeItem | None:
        if c.section_old and c.section_old in section_rems:
            return section_rems[c.section_old]
        if c.change_class is not ChangeClass.ENTITY_REMOVED:
            return None
        name = _name_of(c)
        if len(name) < 4:
            return None
        for parent in section_rems.values():
            if name in _title_of(parent):
                return parent
        return None

    def _absorb(parent: ChangeItem, child: ChangeItem) -> None:
        if child.change_id and child.change_id not in parent.related_ids:
            parent.related_ids.append(child.change_id)
        # Prefer richer body text for evidence when section summary is thin
        if child.change_class in (ChangeClass.ENTITY_ADDED, ChangeClass.FACT_ADDED, ChangeClass.TABLE_ADDED):
            if child.after and (not parent.after or len(child.after) > len(parent.after or "")):
                # Don't overwrite a long section body with a short entity name
                if not parent.after or len(parent.after) < 40:
                    parent.after = child.after
        if child.change_class in (
            ChangeClass.ENTITY_REMOVED,
            ChangeClass.FACT_REMOVED,
            ChangeClass.TABLE_REMOVED,
        ):
            if child.before and (not parent.before or len(parent.before) < 40):
                parent.before = child.before

    out: list[ChangeItem] = []
    for c in changes:
        if c.change_class in _NESTED_IN_SECTION_ADD:
            parent = _parent_add(c)
            if parent is not None:
                _absorb(parent, c)
                continue
        if c.change_class in _NESTED_IN_SECTION_REMOVE:
            parent = _parent_rem(c)
            if parent is not None:
                _absorb(parent, c)
                continue
        out.append(c)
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
