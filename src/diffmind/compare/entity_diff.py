from __future__ import annotations

from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import DocumentMemory, ImpactHint


def diff_entities(old: DocumentMemory, new: DocumentMemory, *, start_id: int = 0) -> list[ChangeItem]:
    changes: list[ChangeItem] = []
    n = start_id
    old_names = {e.name_normalized: e for e in old.entity_index}
    new_names = {e.name_normalized: e for e in new.entity_index}

    for name, oe in old_names.items():
        if name not in new_names:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.ENTITY_REMOVED,
                    impact=ImpactHint.LOW,
                    title=f"Entity removed: {oe.name}",
                    description=oe.name,
                    source_stage="entity",
                )
            )
            n += 1

    for name, ne in new_names.items():
        if name not in old_names:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.ENTITY_ADDED,
                    impact=ImpactHint.LOW,
                    title=f"Entity added: {ne.name}",
                    description=ne.name,
                    source_stage="entity",
                )
            )
            n += 1
    return changes
