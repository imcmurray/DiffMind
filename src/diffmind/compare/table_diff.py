from __future__ import annotations

from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import DocumentMemory, ImpactHint


def diff_tables(old: DocumentMemory, new: DocumentMemory, *, start_id: int = 0) -> list[ChangeItem]:
    changes: list[ChangeItem] = []
    n = start_id
    old_by_h = {tuple(t.headers_normalized): t for t in old.tables}
    new_by_h = {tuple(t.headers_normalized): t for t in new.tables}

    for h, ot in old_by_h.items():
        nt = new_by_h.get(h)
        if not nt:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.TABLE_REMOVED,
                    impact=ImpactHint.MEDIUM,
                    title="Table removed",
                    description=", ".join(ot.headers) or ot.table_id,
                    section_old=ot.section_id,
                    source_stage="table",
                )
            )
            n += 1
        elif ot.row_multiset_hash != nt.row_multiset_hash:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.TABLE_CHANGED,
                    impact=ImpactHint.MEDIUM,
                    title="Table changed",
                    description=", ".join(ot.headers) or ot.table_id,
                    section_old=ot.section_id,
                    section_new=nt.section_id,
                    before=f"{ot.row_count} rows",
                    after=f"{nt.row_count} rows",
                    source_stage="table",
                )
            )
            n += 1

    for h, nt in new_by_h.items():
        if h not in old_by_h:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.TABLE_ADDED,
                    impact=ImpactHint.MEDIUM,
                    title="Table added",
                    description=", ".join(nt.headers) or nt.table_id,
                    section_new=nt.section_id,
                    source_stage="table",
                )
            )
            n += 1
    return changes
