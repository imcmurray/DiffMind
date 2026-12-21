from datetime import datetime, timezone

from diffmind.compare.table_diff import diff_tables
from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import (
    DocumentMemory,
    DocumentProfile,
    ImpactHint,
    MemoryMeta,
    TableMemory,
)


def _tab(
    tid: str,
    h: str = "A",
    sec: str = "s0",
    rows: int = 1,
    headers: tuple[str, ...] = ("Name", "Fee"),
) -> TableMemory:
    return TableMemory(
        table_id=tid,
        section_id=sec,
        headers=list(headers),
        headers_normalized=[x.lower() for x in headers],
        row_count=rows,
        row_multiset_hash=h,
    )


def _mem(*tables: TableMemory) -> DocumentMemory:
    return DocumentMemory(
        meta=MemoryMeta(
            memory_id="x",
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            content_hash="a" * 64,
            doc_fingerprint="b" * 64,
            page_count=1,
        ),
        profile=DocumentProfile(title="T", human_summary="S"),
        outline=[],
        sections={},
        fact_ledger=[],
        entity_index=[],
        tables=list(tables),
    )


def _diff(old: list[TableMemory], new: list[TableMemory], **kw) -> list[ChangeItem]:
    return diff_tables(_mem(*old), _mem(*new), **kw)


def _item(n: int, cls: ChangeClass, title: str, desc: str, **kw) -> ChangeItem:
    return ChangeItem(
        change_id=f"ch_{n}",
        change_class=cls,
        impact=ImpactHint.MEDIUM,
        title=title,
        description=desc,
        source_stage="table",
        **kw,
    )


def _summary(changes: list[ChangeItem]) -> list[tuple]:
    return [(c.change_class, c.section_old, c.section_new, c.before, c.after) for c in changes]


CHANGED = ChangeClass.TABLE_CHANGED
REMOVED = ChangeClass.TABLE_REMOVED
ADDED = ChangeClass.TABLE_ADDED


# --- criteria 1-5: unique headers ---


def test_c01_changed_all_fields():
    out = _diff(
        [_tab("t0", "A", "s0", 2)],
        [_tab("n0", "X", "s9", 5)],
    )
    assert out == [
        _item(
            0,
            CHANGED,
            "Table changed",
            "Name, Fee",
            section_old="s0",
            section_new="s9",
            before="2 rows",
            after="5 rows",
        )
    ]


def test_c02_removed_all_fields():
    out = _diff([_tab("t0", sec="s3")], [])
    assert out == [_item(0, REMOVED, "Table removed", "Name, Fee", section_old="s3")]
    assert (out[0].section_new, out[0].before, out[0].after) == (None, None, None)


def test_c03_added_all_fields():
    out = _diff([], [_tab("n0", sec="s4")])
    assert out == [_item(0, ADDED, "Table added", "Name, Fee", section_new="s4")]
    assert (out[0].section_old, out[0].before, out[0].after) == (None, None, None)


def test_c04_unchanged():
    assert _diff([_tab("t0")], [_tab("n0")]) == []


def test_c05_output_order_unique_headers():
    old = [
        _tab("t0", "A", headers=("r1",)),
        _tab("t1", "A", headers=("c1",)),
        _tab("t2", "A", headers=("r2",)),
        _tab("t3", "A", headers=("c2",)),
    ]
    new = [
        _tab("n0", "A", headers=("a1",)),
        _tab("n1", "X", headers=("c2",)),
        _tab("n2", "A", headers=("a2",)),
        _tab("n3", "X", headers=("c1",)),
    ]
    out = _diff(old, new)
    assert [(c.change_class, c.description) for c in out] == [
        (REMOVED, "r1"),
        (CHANGED, "c1"),
        (REMOVED, "r2"),
        (CHANGED, "c2"),
        (ADDED, "a1"),
        (ADDED, "a2"),
    ]


# --- criteria 6-10: repeated headers ---


def test_c06_first_of_two_changed():
    out = _diff(
        [_tab("t0", "A", rows=1), _tab("t1", "B", rows=2)],
        [_tab("n0", "X", rows=3), _tab("n1", "B", rows=2)],
    )
    assert _summary(out) == [(CHANGED, "s0", "s0", "1 rows", "3 rows")]


def test_c07_one_of_two_removed():
    a = _tab("t0", "A", "sa")
    b = _tab("t1", "B", "sb")
    assert _summary(_diff([a, b], [b])) == [(REMOVED, "sa", None, None, None)]
    assert _summary(_diff([a, b], [a])) == [(REMOVED, "sb", None, None, None)]


def test_c08_table_inserted_before():
    out = _diff([_tab("t0", "A")], [_tab("n0", "X", "s0"), _tab("n1", "A")])
    assert _summary(out) == [(ADDED, None, "s0", None, None)]
    assert out[0].change_id == "ch_0"


def test_c09_reordered_same_section():
    assert _diff([_tab("t0", "A"), _tab("t1", "B")], [_tab("n0", "B"), _tab("n1", "A")]) == []


def test_c09_reordered_swapped_sections():
    old = [_tab("t0", "A", "s0"), _tab("t1", "B", "s1")]
    new = [_tab("n0", "B", "s0"), _tab("n1", "A", "s1")]
    assert _diff(old, new) == []


def test_c10_identical_twins_one_removed():
    twin = _tab("t0", "A")
    for old in ([twin, twin.model_copy()], [twin, twin]):
        out = _diff(old, [twin])
        assert _summary(out) == [(REMOVED, "s0", None, None, None)]


def test_c10_identical_twins_one_added():
    twin = _tab("t0", "A")
    assert _summary(_diff([twin], [twin, twin])) == [(ADDED, None, "s0", None, None)]


# --- criteria 11-13 and pass ordering ---


def test_c11_same_section_preference_for_changed():
    out = _diff(
        [_tab("t0", "A", "s0", 1), _tab("t1", "B", "s1", 2)],
        [_tab("n0", "X", "s1", 3), _tab("n1", "Y", "s0", 4)],
    )
    assert _summary(out) == [
        (CHANGED, "s0", "s0", "1 rows", "4 rows"),
        (CHANGED, "s1", "s1", "2 rows", "3 rows"),
    ]


def test_c12_document_order_fallback():
    out = _diff(
        [_tab("t0", "A", "s0", 1), _tab("t1", "B", "s1", 2)],
        [_tab("n0", "X", "s2", 3), _tab("n1", "Y", "s3", 4)],
    )
    assert _summary(out) == [
        (CHANGED, "s0", "s2", "1 rows", "3 rows"),
        (CHANGED, "s1", "s3", "2 rows", "4 rows"),
    ]
    assert [c.change_id for c in out] == ["ch_0", "ch_1"]


def test_c13_same_section_among_equal_hashes():
    out = _diff([_tab("t0", "A", "s0"), _tab("t1", "A", "s1")], [_tab("n0", "A", "s1")])
    assert _summary(out) == [(REMOVED, "s0", None, None, None)]


def test_exact_hash_pass_completes_before_section_pass():
    # An early changed table must not take a later table's exact-hash match.
    out = _diff([_tab("t0", "X", "s0"), _tab("t1", "A", "s1")], [_tab("n0", "A", "s0")])
    assert _summary(out) == [(REMOVED, "s0", None, None, None)]


def test_section_pass_completes_before_fallback():
    # An early table must not take a later table's same-section match.
    out = _diff(
        [_tab("t0", "A", "s0", 1), _tab("t1", "B", "s1", 2)],
        [_tab("n0", "X", "s1", 3)],
    )
    assert _summary(out) == [
        (REMOVED, "s0", None, None, None),
        (CHANGED, "s1", "s1", "2 rows", "3 rows"),
    ]


def test_first_new_table_in_document_order_is_taken():
    out = _diff(
        [_tab("t0", "A", rows=1)],
        [_tab("n0", "X", rows=2), _tab("n1", "Y", rows=3)],
    )
    assert _summary(out) == [
        (CHANGED, "s0", "s0", "1 rows", "2 rows"),
        (ADDED, None, "s0", None, None),
    ]


def test_output_follows_document_order_across_interleaved_groups():
    old = [
        _tab("t0", "A", "o0", headers=("p",)),
        _tab("t1", "A", "o1", headers=("q",)),
        _tab("t2", "B", "o2", headers=("p",)),
    ]
    new = [
        _tab("n0", "Z", "m0", headers=("z",)),
        _tab("n1", "X", "o0", headers=("p",)),
        _tab("n2", "Y", "o2", headers=("p",)),
        _tab("n3", "Z", "m3", headers=("p",)),
    ]
    out = _diff(old, new)
    assert [(c.change_class, c.section_old, c.section_new) for c in out] == [
        (CHANGED, "o0", "o0"),
        (REMOVED, "o1", None),
        (CHANGED, "o2", "o2"),
        (ADDED, None, "m0"),
        (ADDED, None, "m3"),
    ]
    assert [c.change_id for c in out] == [f"ch_{i}" for i in range(5)]


def test_different_headers_never_pair_even_with_equal_hash():
    out = _diff([_tab("t0", "A", headers=("p",))], [_tab("n0", "A", headers=("q",))])
    assert [(c.change_class, c.description) for c in out] == [(REMOVED, "p"), (ADDED, "q")]


def test_grouping_uses_normalized_headers_and_old_description():
    old = _tab("t0", "A", headers=("Name", "Fee"))
    new = _tab("n0", "X", headers=("NAME", "FEE"))
    out = _diff([old], [new])
    assert [(c.change_class, c.description) for c in out] == [(CHANGED, "Name, Fee")]


# --- criteria 14-18 and remaining edge cases ---


def test_c14_empty_headers_only_first_changes():
    out = _diff(
        [_tab("t0", "A", headers=()), _tab("t1", "B", headers=())],
        [_tab("n0", "X", headers=()), _tab("n1", "B", headers=())],
    )
    assert [(c.change_class, c.description) for c in out] == [(CHANGED, "t0")]


def test_c14_empty_headers_added_and_removed():
    one = _tab("t0", "A", headers=())
    two = _tab("t1", "B", headers=())
    removed = _diff([one, two], [one])
    added = _diff([one], [one, two])
    assert [(c.change_class, c.description) for c in removed] == [(REMOVED, "t1")]
    assert [(c.change_class, c.description) for c in added] == [(ADDED, "t1")]


def test_c15_empty_and_headed_never_pair():
    out = _diff([_tab("t0", "A", headers=())], [_tab("n0", "A")])
    assert [(c.change_class, c.description) for c in out] == [
        (REMOVED, "t0"),
        (ADDED, "Name, Fee"),
    ]


def test_c16_both_empty():
    assert _diff([], []) == []
    assert _diff([], [], start_id=5) == []


def test_only_one_side_has_tables():
    tables = [_tab("t0", "A"), _tab("t1", "B")]
    assert [c.change_class for c in _diff(tables, [])] == [REMOVED, REMOVED]
    assert [c.change_class for c in _diff([], tables)] == [ADDED, ADDED]


def _mixed() -> tuple[list[TableMemory], list[TableMemory]]:
    old = [
        _tab("t0", "A", headers=("same",)),
        _tab("t1", "A", headers=("chg",)),
        _tab("t2", "A", headers=("gone",)),
    ]
    new = [
        _tab("n0", "A", headers=("same",)),
        _tab("n1", "X", headers=("chg",)),
        _tab("n2", "A", headers=("new",)),
    ]
    return old, new


def test_c17_ids_from_start_id_without_gaps():
    out = _diff(*_mixed(), start_id=7)
    assert [(c.change_id, c.change_class) for c in out] == [
        ("ch_7", CHANGED),
        ("ch_8", REMOVED),
        ("ch_9", ADDED),
    ]


def test_c18_deterministic_and_inputs_not_mutated():
    old_t, new_t = _mixed()
    old, new = _mem(*old_t), _mem(*new_t)
    before = (old.model_dump(), new.model_dump())
    first = diff_tables(old, new)
    assert diff_tables(old, new) == first
    assert (old.model_dump(), new.model_dump()) == before


def test_empty_hashes_count_as_equal():
    assert _diff([_tab("t0", "")], [_tab("n0", "")]) == []


def test_equal_hash_ignores_row_count_and_section_move():
    assert _diff([_tab("t0", "A", "s0", 10)], [_tab("n0", "A", "s5", 20)]) == []
