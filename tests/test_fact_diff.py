from datetime import datetime, timezone

from diffmind.compare.align import AlignmentEntry
from diffmind.compare.fact_diff import diff_facts
from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import (
    DocumentMemory,
    DocumentProfile,
    Fact,
    FactType,
    ImpactHint,
    MemoryMeta,
)

CHANGED = ChangeClass.FACT_CHANGED
MOVED = ChangeClass.FACT_MOVED
REMOVED = ChangeClass.FACT_REMOVED
ADDED = ChangeClass.FACT_ADDED

X = "duration|14 day|ctx1"
Y = "duration|21 day|ctx1"  # same anchor as X
Z = "money|500|ctx9"


def _fact(
    fid: str,
    key: str = X,
    sec: str = "s0",
    value: str | None = None,
    label: str | None = None,
    snippet: str | None = None,
    impact: ImpactHint = ImpactHint.UNKNOWN,
) -> Fact:
    ftype, norm, _ = key.split("|")
    return Fact(
        fact_id=fid,
        fact_key=key,
        fact_type=FactType(ftype),
        label=label if label is not None else f"label {ftype}",
        value_raw=value if value is not None else f"{norm} raw",
        value_normalized=norm,
        section_id=sec,
        context_snippet=snippet,
        context_hash="h" * 16,
        impact_hint=impact,
    )


def _mem(*facts: Fact) -> DocumentMemory:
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
        fact_ledger=list(facts),
        entity_index=[],
    )


def _al(old: str, new: str) -> AlignmentEntry:
    return AlignmentEntry(old_id=old, new_id=new, score=1.0, match_type="aligned")


def _new_only(new: str) -> AlignmentEntry:
    return AlignmentEntry(old_id=None, new_id=new, score=0.0, match_type="added")


def _old_only(old: str) -> AlignmentEntry:
    return AlignmentEntry(old_id=old, new_id=None, score=0.0, match_type="removed")


SAME2 = [_al("s0", "s0"), _al("s1", "s1")]


def _diff(old: list[Fact], new: list[Fact], alignment=None, **kw) -> list[ChangeItem]:
    if alignment is None:
        alignment = [_al("s0", "s0")]
    return diff_facts(_mem(*old), _mem(*new), alignment, **kw)


def _classes(changes: list[ChangeItem]) -> list[ChangeClass]:
    return [c.change_class for c in changes]


def _ids(changes: list[ChangeItem]) -> list[tuple]:
    return [(c.change_class, *c.related_ids[:-1]) for c in changes]


# --- criteria 1-2: moves ---


def test_c01_move_between_aligned_sections_all_fields():
    out = _diff(
        [_fact("o1", sec="s0", value="14 days")],
        [_fact("n1", sec="s1", value="14 Days")],
        SAME2,
    )
    assert out == [
        ChangeItem(
            change_id="ch_0",
            change_class=MOVED,
            impact=ImpactHint.LOW,
            title="Fact moved: label duration",
            description="Same value moved sections (s0 → s1)",
            before="14 days",
            after="14 Days",
            section_old="s0",
            section_new="s1",
            fact_type=FactType.DURATION,
            related_ids=["o1", "n1", f"key:{X}"],
            source_stage="fact",
        )
    ]


def test_c02_move_with_coinciding_section_ids():
    out = _diff(
        [_fact("o1", sec="s1")],
        [_fact("n1", sec="s1")],
        [_al("s0", "s1"), _al("s1", "s2"), _new_only("s0")],
    )
    assert _classes(out) == [MOVED]
    assert (out[0].section_old, out[0].section_new) == ("s1", "s1")


# --- criteria 3-5: duplicates ---


def test_c03_equal_duplicates_produce_nothing():
    old = [_fact("o1"), _fact("o2")]
    new = [_fact("n1"), _fact("n2")]
    assert _diff(old, new) == []


def test_c04_extra_duplicate_in_new():
    out = _diff([_fact("o1")], [_fact("n1"), _fact("n2")])
    assert _ids(out) == [(ADDED, "n2")]


def test_c05_extra_duplicate_in_old():
    out = _diff([_fact("o1"), _fact("o2")], [_fact("n1")])
    assert _ids(out) == [(REMOVED, "o2")]


def test_surplus_count_is_exact_for_larger_differences():
    old = [_fact("o1")]
    new = [_fact(f"n{i}") for i in range(1, 5)]
    assert _ids(_diff(old, new)) == [(ADDED, "n2"), (ADDED, "n3"), (ADDED, "n4")]
    assert _ids(_diff(new, old)) == [(REMOVED, "n2"), (REMOVED, "n3"), (REMOVED, "n4")]


# --- criteria 6-8: value changes ---


def test_c06_anchor_value_change_all_fields():
    out = _diff(
        [_fact("o1", X, value="14 days")],
        [_fact("n1", Y, value="21 days")],
    )
    assert out == [
        ChangeItem(
            change_id="ch_0",
            change_class=CHANGED,
            impact=ImpactHint.HIGH,
            title="Changed duration: label duration",
            description="14 days → 21 days",
            before="14 days",
            after="21 days",
            section_old="s0",
            section_new="s0",
            fact_type=FactType.DURATION,
            related_ids=["o1", "n1", f"key:{X}", f"key:{Y}"],
            source_stage="fact",
        )
    ]


SNIP = "the tenant must give written notice before leaving the premises"


def test_c07_fuzzy_value_change():
    old = _fact("o1", "duration|14 day|aaa", value="14 days", label="notice period", snippet=SNIP)
    new = _fact("n1", "duration|21 day|bbb", value="21 days", label="notice period", snippet=SNIP + " now")
    out = _diff([old], [new])
    assert _ids([out[0]]) == [(CHANGED, "o1", "n1", f"key:{old.fact_key}")]
    assert len(out) == 1
    assert (out[0].before, out[0].after) == ("14 days", "21 days")


def test_fuzzy_match_with_equal_values_is_silent():
    old = _fact("o1", "duration|14 day|aaa", label="notice period", snippet=SNIP)
    new = _fact("n1", "duration|14 day|bbb", label="notice period", snippet=SNIP)
    assert _diff([old], [new]) == []


def test_c08_value_change_beside_duplicate():
    out = _diff(
        [_fact("o1", X), _fact("o2", X)],
        [_fact("n1", X), _fact("n2", Y)],
    )
    assert _classes(out) == [CHANGED]
    assert out[0].related_ids == ["o2", "n2", f"key:{X}", f"key:{Y}"]
    assert (out[0].before, out[0].after) == ("14 day raw", "21 day raw")


# --- criteria 9-10: plain add / remove ---


def test_c09_plain_add_all_fields():
    out = _diff([], [_fact("n1", Z, value="$500")])
    assert out == [
        ChangeItem(
            change_id="ch_0",
            change_class=ADDED,
            impact=ImpactHint.MEDIUM,
            title="Added money: label money",
            description="$500",
            after="$500",
            section_new="s0",
            fact_type=FactType.MONEY,
            related_ids=["n1", f"key:{Z}"],
            source_stage="fact",
        )
    ]
    assert (out[0].section_old, out[0].before) == (None, None)


def test_c10_plain_remove_all_fields():
    out = _diff([_fact("o1", Z, value="$500")], [])
    assert out == [
        ChangeItem(
            change_id="ch_0",
            change_class=REMOVED,
            impact=ImpactHint.MEDIUM,
            title="Removed money: label money",
            description="$500",
            before="$500",
            section_old="s0",
            fact_type=FactType.MONEY,
            related_ids=["o1", f"key:{Z}"],
            source_stage="fact",
        )
    ]
    assert (out[0].section_new, out[0].after) == (None, None)


def test_add_and_remove_keep_fact_impact_hint():
    out = _diff(
        [_fact("o1", Z, impact=ImpactHint.CRITICAL)],
        [_fact("n1", "date|2026-01-01|ctx2", impact=ImpactHint.LOW)],
    )
    assert [(c.change_class, c.impact) for c in out] == [
        (REMOVED, ImpactHint.CRITICAL),
        (ADDED, ImpactHint.LOW),
    ]


# --- criterion 11: one-to-one moves ---


def test_c11_two_old_one_new_move():
    out = _diff(
        [_fact("o1", sec="s0"), _fact("o2", sec="s0")],
        [_fact("n1", sec="s1")],
        SAME2,
    )
    assert _ids(out) == [(MOVED, "o1", "n1"), (REMOVED, "o2")]


def test_c11_two_and_two_move():
    out = _diff(
        [_fact("o1", sec="s0"), _fact("o2", sec="s0")],
        [_fact("n1", sec="s1"), _fact("n2", sec="s1")],
        SAME2,
    )
    assert _ids(out) == [(MOVED, "o1", "n1"), (MOVED, "o2", "n2")]
    assert [c.change_id for c in out] == ["ch_0", "ch_1"]


def test_one_old_two_new_move():
    out = _diff(
        [_fact("o1", sec="s0")],
        [_fact("n1", sec="s1"), _fact("n2", sec="s1")],
        SAME2,
    )
    assert _ids(out) == [(MOVED, "o1", "n1"), (ADDED, "n2")]


# --- criterion 12: unaligned sections ---


def test_c12_fact_only_in_unaligned_section_is_silent():
    assert _diff([], [_fact("n1", sec="s1")], [_new_only("s1")]) == []
    assert _diff([_fact("o1", sec="s1")], [], [_old_only("s1")]) == []


def test_c12_move_from_removed_to_added_section():
    out = _diff(
        [_fact("o1", sec="s1")],
        [_fact("n1", sec="s2")],
        [_old_only("s1"), _new_only("s2")],
    )
    assert _ids(out) == [(MOVED, "o1", "n1")]


def test_c12_move_from_aligned_to_added_section():
    out = _diff(
        [_fact("o1", sec="s0")],
        [_fact("n1", sec="s1")],
        [_al("s0", "s0"), _new_only("s1")],
    )
    assert _ids(out) == [(MOVED, "o1", "n1")]


def test_move_from_removed_to_aligned_section_is_not_an_add():
    out = _diff(
        [_fact("o1", sec="s1")],
        [_fact("n1", sec="s0")],
        [_al("s0", "s0"), _old_only("s1")],
    )
    assert _ids(out) == [(MOVED, "o1", "n1")]


def test_unaligned_sections_with_same_id_string_report_move():
    out = _diff(
        [_fact("o1", sec="s1")],
        [_fact("n1", sec="s1")],
        [_old_only("s1"), _new_only("s1")],
    )
    assert _ids(out) == [(MOVED, "o1", "n1")]


# --- criterion 13: value change beats move ---


def test_c13_anchor_change_beats_move():
    out = _diff(
        [_fact("o1", X, "s0")],
        [_fact("n1", Y, "s0"), _fact("n2", X, "s1")],
        SAME2,
    )
    assert _classes(out) == [CHANGED, ADDED]
    assert out[0].related_ids == ["o1", "n1", f"key:{X}", f"key:{Y}"]
    assert out[1].related_ids == ["n2", f"key:{X}"]
    assert out[1].section_new == "s1"


def test_fuzzy_change_beats_move():
    old_key, new_key = "duration|14 day|aaa", "duration|21 day|bbb"
    out = _diff(
        [_fact("o1", old_key, "s0", snippet=SNIP)],
        [_fact("n1", new_key, "s0", snippet=SNIP), _fact("n2", old_key, "s1", snippet=SNIP)],
        SAME2,
    )
    assert _ids([out[0]]) == [(CHANGED, "o1", "n1", f"key:{old_key}")]
    assert _classes(out) == [CHANGED, ADDED]
    assert out[1].related_ids == ["n2", f"key:{old_key}"]


# --- criterion 14: ids and order ---


def _mixed() -> tuple[list[Fact], list[Fact]]:
    date = "date|2026-01-01|d1"
    pct = "percent|5|p1"
    old = [
        _fact("o_rm", Z, "s0"),
        _fact("o_mv", date, "s0"),
        _fact("o_ch", X, "s1"),
    ]
    new = [
        _fact("n_mv", date, "s1"),
        _fact("n_ch", Y, "s1"),
        _fact("n_add", pct, "s1"),
    ]
    return old, new


def test_c14_order_and_ids():
    out = _diff(*_mixed(), SAME2, start_id=7)
    assert [(c.change_id, c.change_class) for c in out] == [
        ("ch_7", CHANGED),
        ("ch_8", MOVED),
        ("ch_9", REMOVED),
        ("ch_10", ADDED),
    ]


def test_leftovers_follow_alignment_order_removed_then_added():
    old = [
        _fact("o1", "money|1|a", "s0"),
        _fact("o2", "money|2|b", "s1"),
        _fact("o3", "money|3|c", "s1"),
    ]
    new = [
        _fact("n1", "date|x|d", "s0"),
        _fact("n2", "date|y|e", "s1"),
        _fact("n3", "date|z|f", "s1"),
    ]
    out = _diff(old, new, [_al("s1", "s1"), _al("s0", "s0")])
    assert _ids(out) == [
        (REMOVED, "o2"),
        (REMOVED, "o3"),
        (ADDED, "n2"),
        (ADDED, "n3"),
        (REMOVED, "o1"),
        (ADDED, "n1"),
    ]
    assert [c.change_id for c in out] == [f"ch_{i}" for i in range(6)]


# --- criterion 15 and remaining edge cases ---


def test_c15_empty_ledgers():
    assert _diff([], [], []) == []
    assert _diff([], []) == []
    assert _diff([], [], SAME2, start_id=3) == []


def test_empty_alignment_with_facts_does_not_raise():
    assert _diff([_fact("o1", X)], [_fact("n1", Z)], []) == []


def test_deterministic_and_inputs_not_mutated():
    old_f, new_f = _mixed()
    old, new = _mem(*old_f), _mem(*new_f)
    alignment = list(SAME2)
    before = (old.model_dump(), new.model_dump())
    first = diff_facts(old, new, alignment)
    assert diff_facts(old, new, alignment) == first
    assert (old.model_dump(), new.model_dump()) == before
    assert alignment == SAME2
