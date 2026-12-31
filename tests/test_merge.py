import pytest

from diffmind.compare.merge import collapse_section_scoped
from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import ImpactHint

# (side attribute, other side attribute, section, fact, table, entity)
SIDES = {
    "added": (
        "section_new",
        "section_old",
        ChangeClass.SECTION_ADDED,
        ChangeClass.FACT_ADDED,
        ChangeClass.TABLE_ADDED,
        ChangeClass.ENTITY_ADDED,
    ),
    "removed": (
        "section_old",
        "section_new",
        ChangeClass.SECTION_REMOVED,
        ChangeClass.FACT_REMOVED,
        ChangeClass.TABLE_REMOVED,
        ChangeClass.ENTITY_REMOVED,
    ),
}


@pytest.fixture(params=sorted(SIDES))
def side(request):
    return SIDES[request.param]


def _item(
    cid: str,
    cls: ChangeClass,
    description: str = "made up text",
    title: str | None = None,
    **kw,
) -> ChangeItem:
    return ChangeItem(
        change_id=cid,
        change_class=cls,
        impact=next(iter(ImpactHint)),
        title=title if title is not None else f"{cls.value}: {description}",
        description=description,
        **kw,
    )


def _run_unfolded(items: list[ChangeItem]) -> None:
    before = [c.model_copy(deep=True) for c in items]
    out = collapse_section_scoped(items)
    assert out == before


# Criteria 1 and 4
def test_fact_and_table_fold_on_matching_section_id(side):
    attr, _, sec_cls, fact_cls, table_cls, _ = side
    section = _item("sec", sec_cls, "Quarterly Widgets", **{attr: "s5"})
    fact = _item("f", fact_cls, "purple otter", **{attr: "s5"})
    table = _item("t", table_cls, "green heron", **{attr: "s5"})

    out = collapse_section_scoped([section, fact, table])

    assert [c.change_id for c in out] == ["sec"]
    assert out[0].related_ids == ["f", "t"]


# Criteria 2, 3, 5 and 9
@pytest.mark.parametrize("kind", ["fact", "table"])
@pytest.mark.parametrize("child_sec", ["s3", "", None])
def test_title_text_never_folds_fact_or_table(side, kind, child_sec):
    """Covers other id (criteria 2, 3, 5), no id (criterion 6) and empty id."""
    attr, _, sec_cls, fact_cls, table_cls, _ = side
    cls = fact_cls if kind == "fact" else table_cls
    section = _item("sec", sec_cls, title="Section: 30 Days Notice", **{attr: "s5"})
    child = _item("c", cls, "30 days", **{attr: child_sec})

    _run_unfolded([section, child])


# Criterion 6, child listed first
def test_order_kept_when_child_precedes_section(side):
    attr, _, sec_cls, fact_cls, _, _ = side
    fact = _item("f", fact_cls, "30 DAYS")
    section = _item("sec", sec_cls, title="Section: 30 days notice", **{attr: "s5"})

    _run_unfolded([fact, section])


def test_sides_do_not_mix(side):
    attr, other, sec_cls, fact_cls, table_cls, _ = side
    section = _item("sec", sec_cls, "Quarterly Widgets", **{attr: "s5"})
    # The child carries the matching id only on the opposite side's attribute.
    fact = _item("f", fact_cls, "purple otter", **{other: "s5"})
    table = _item("t", table_cls, "green heron", **{other: "s5"})

    _run_unfolded([section, fact, table])


@pytest.mark.parametrize("add_first", [True, False])
def test_child_not_matched_against_opposite_kind_section(add_first):
    add = _item("a", ChangeClass.SECTION_ADDED, "Alpha", section_new="s1")
    rem = _item("r", ChangeClass.SECTION_REMOVED, "Beta", section_old="s2")
    # Both ids set on each child; only the own-side id may be used.
    fa = _item("fa", ChangeClass.FACT_ADDED, "one", section_new="s2", section_old="s2")
    fr = _item("fr", ChangeClass.FACT_REMOVED, "two", section_new="s1", section_old="s1")
    sections = [add, rem] if add_first else [rem, add]

    _run_unfolded([*sections, fa, fr])


# Criterion 7
def test_entity_folds_by_title_ignoring_case(side):
    attr, _, sec_cls, _, _, entity_cls = side
    section = _item("sec", sec_cls, title="Section: ACME Widgets Guild", **{attr: "s5"})
    entity = _item(
        "e", entity_cls, "acme widgets", title="Entity: acme widgets", **{attr: "s3"}
    )

    out = collapse_section_scoped([section, entity])

    assert [c.change_id for c in out] == ["sec"]
    assert out[0].related_ids == ["e"]


def test_entity_section_id_wins_over_title(side):
    attr, _, sec_cls, _, _, entity_cls = side
    by_title = _item("t", sec_cls, title="Section: Zorblax Holdings", **{attr: "s1"})
    by_id = _item("i", sec_cls, title="Section: Unrelated", **{attr: "s2"})
    entity = _item("e", entity_cls, "Zorblax", title="Entity: Zorblax", **{attr: "s2"})

    out = collapse_section_scoped([by_title, by_id, entity])

    assert [c.change_id for c in out] == ["t", "i"]
    assert out[0].related_ids == []
    assert out[1].related_ids == ["e"]


def test_entity_title_fallback_takes_first_card(side):
    attr, _, sec_cls, _, _, entity_cls = side
    first = _item("a", sec_cls, title="Section: Zorblax one", **{attr: "s1"})
    second = _item("b", sec_cls, title="Section: Zorblax two", **{attr: "s2"})
    entity = _item("e", entity_cls, "Zorblax", title="Entity: Zorblax", **{attr: "s9"})

    out = collapse_section_scoped([first, second, entity])

    assert [c.related_ids for c in out] == [["e"], []]


def test_short_entity_name_does_not_use_title_fallback(side):
    attr, _, sec_cls, _, _, entity_cls = side
    section = _item("sec", sec_cls, title="Section: Qix Group", **{attr: "s5"})
    entity = _item("e", entity_cls, "Qix", title="Entity: Qix", **{attr: "s3"})

    _run_unfolded([section, entity])


# Criterion 8
def test_no_section_cards_returns_items_unchanged():
    items = [
        _item("f", ChangeClass.FACT_ADDED, section_new="s1"),
        _item("t", ChangeClass.TABLE_REMOVED, section_old="s1"),
        _item("e", ChangeClass.ENTITY_ADDED, section_new="s1"),
    ]
    _run_unfolded(items)


def test_empty_list():
    assert collapse_section_scoped([]) == []


@pytest.mark.parametrize(
    "cls",
    [ChangeClass.FACT_CHANGED, ChangeClass.FACT_MOVED, ChangeClass.TABLE_CHANGED],
)
def test_other_classes_never_fold(side, cls):
    attr, _, sec_cls, _, _, _ = side
    section = _item("sec", sec_cls, title="Section: 30 Days Notice", **{attr: "s5"})
    child = _item("c", cls, "30 days", section_old="s5", section_new="s5")

    _run_unfolded([section, child])


# Criterion 9, mixed: folding one child must not disturb the others
def test_folded_and_unfolded_mixed_keeps_order(side):
    attr, _, sec_cls, fact_cls, table_cls, _ = side
    section = _item("sec", sec_cls, title="Section: 30 Days Notice", **{attr: "s5"})
    keep1 = _item("k1", fact_cls, "30 days", **{attr: "s3"})
    fold = _item("f", fact_cls, "purple otter", **{attr: "s5"})
    keep2 = _item("k2", table_cls, "notice", **{attr: "s4"})
    originals = [keep1.model_copy(deep=True), keep2.model_copy(deep=True)]

    out = collapse_section_scoped([keep1, section, fold, keep2])

    assert [c.change_id for c in out] == ["k1", "sec", "k2"]
    assert [out[0], out[2]] == originals
    assert out[1].related_ids == ["f"]
