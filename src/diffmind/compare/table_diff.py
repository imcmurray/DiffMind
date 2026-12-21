from __future__ import annotations

from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import DocumentMemory, ImpactHint, TableMemory


def _pair_tables(old: list[TableMemory], new: list[TableMemory]) -> dict[int, int]:
    """Map index in old.tables -> index in new.tables for every matched pair."""
    groups: dict[tuple[str, ...], tuple[list[int], list[int]]] = {}
    for i, t in enumerate(old):
        groups.setdefault(tuple(t.headers_normalized), ([], []))[0].append(i)
    for j, t in enumerate(new):
        groups.setdefault(tuple(t.headers_normalized), ([], []))[1].append(j)

    # Strongest condition first; each pass covers the whole group before the next.
    passes = (
        lambda o, c: o.row_multiset_hash == c.row_multiset_hash and o.section_id == c.section_id,
        lambda o, c: o.row_multiset_hash == c.row_multiset_hash,
        lambda o, c: o.section_id == c.section_id,
        lambda o, c: True,
    )

    pairs: dict[int, int] = {}
    for old_left, new_left in groups.values():
        for matches in passes:
            for i in list(old_left):
                j = next((j for j in new_left if matches(old[i], new[j])), None)
                if j is not None:
                    pairs[i] = j
                    old_left.remove(i)
                    new_left.remove(j)
    return pairs


def diff_tables(old: DocumentMemory, new: DocumentMemory, *, start_id: int = 0) -> list[ChangeItem]:
    changes: list[ChangeItem] = []
    n = start_id
    pairs = _pair_tables(old.tables, new.tables)

    for i, ot in enumerate(old.tables):
        j = pairs.get(i)
        if j is None:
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
            continue
        nt = new.tables[j]
        if ot.row_multiset_hash != nt.row_multiset_hash:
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

    matched_new = set(pairs.values())
    for j, nt in enumerate(new.tables):
        if j not in matched_new:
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
