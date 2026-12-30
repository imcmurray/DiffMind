from pathlib import Path

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from diffmind.visual.page_layers import is_template_line
from diffmind.visual.pdf_visual_diff import (
    build_visual_diff,
    cluster_entries,
    extract_lines,
)


def _cal_pdf(
    path: Path,
    entries: list[tuple[str, str, str]],
    *,
    with_footer: bool = False,
    last_comment: str = "Comment: reset from 01/01/2026",
) -> None:
    """entries: (time, case, name)"""
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle("Anticipated Hearings")
    y = 720
    c.setFont("Helvetica-Bold", 14)
    c.drawString(72, y, "Anticipated Hearings — Judge Test")
    y -= 36
    c.setFont("Helvetica", 11)
    for time, case, name in entries:
        c.drawString(72, y, time)
        y -= 14
        c.drawString(72, y, case)
        y -= 14
        c.drawString(72, y, name)
        y -= 14
        c.drawString(72, y, "Ch 7")
        y -= 14
        c.drawString(72, y, "Trustee: Jones tr")
        y -= 14
        c.drawString(72, y, last_comment)
        y -= 28
    if with_footer:
        # Classic calendar page chrome — must NOT enter entry bboxes / crops
        c.setFont("Helvetica", 8)
        c.drawString(72, 48, "Current as of 07/28/2026 at 3:38 PM")
        c.drawString(300, 48, "Printed for Wednesday, August 12, 2026")
        c.drawString(72, 34, "Parameters: Show Stricken, Show Watermark")
        c.drawString(480, 34, "Page 26 of 26")
    c.save()


def test_visual_calendar_add_remove(tmp_path: Path):
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    _cal_pdf(
        old_p,
        [
            ("01:30 PM", "25-27814", "Drew Ellis Lunt"),
            ("02:00 PM", "26-20225", "Patrick Michael Peters"),
            ("02:30 PM", "26-11111", "Alice Example"),
        ],
    )
    _cal_pdf(
        new_p,
        [
            ("01:30 PM", "25-27814", "Drew Ellis Lunt"),
            # 26-20225 removed
            ("02:30 PM", "26-11111", "Alice Example"),
            ("03:00 PM", "26-99999", "New Hearing Party"),  # added
        ],
    )
    out = tmp_path / "vis"
    result = build_visual_diff(old_p, new_p, out, include_context=True)
    assert result.entry_stats["removed"] >= 1
    assert result.entry_stats["added"] >= 1
    assert result.pages
    assert result.scenes
    # Every add/remove scene should expose BOTH sides (anchor + callout)
    for sc in result.scenes:
        if sc["kind"] in ("added", "removed"):
            assert sc.get("old_url"), sc
            assert sc.get("new_url"), sc
    for p in result.pages:
        assert Path(p.path).is_file()
        assert Path(p.path).stat().st_size > 500


def test_cluster_time_entries(tmp_path: Path):
    p = tmp_path / "c.pdf"
    _cal_pdf(p, [("01:30 PM", "25-27814", "A"), ("02:00 PM", "26-20225", "B")])
    lines = extract_lines(p)
    entries = cluster_entries(lines)
    assert len(entries) >= 2


def test_template_line_detection():
    assert is_template_line("Page 26 of 26")
    assert is_template_line("Printed for Wednesday, August 12, 2026")
    assert is_template_line("Current as of 07/28/2026 at 3:38 PM")
    assert is_template_line("Parameters: Show Stricken, Show Watermark")
    # Hearing content must never be treated as template
    assert not is_template_line("02:00 PM")
    assert not is_template_line("25-26485  Jason Michael Martinez")
    assert not is_template_line("Stricken from the calendar")
    assert not is_template_line("Comment: Trustee withdrew the motion")
    # Geometric footer zone: short non-docket line near bottom of letter page
    assert is_template_line("Some footer bit", y_mid=770, page_height=792)


def test_footer_not_in_entry_bbox(tmp_path: Path):
    """Page chrome is classified as template and never enters entry bboxes."""
    p = tmp_path / "footer.pdf"
    _cal_pdf(
        p,
        [("02:00 PM", "25-26485", "Jason Michael Martinez")],
        with_footer=True,
        last_comment="Comment: Trustee withdrew the motion (gci 7/6/26)",
    )
    lines = extract_lines(p, content_only=False)
    # Template lines are kept (layered model) but not mixed into content roles
    template_blob = "\n".join(L.text for L in lines if is_template_line(L.text, y_mid=L.y_mid, page_height=792))
    assert "Printed for" in template_blob or any(
        "Printed for" in L.text for L in lines
    )
    content_blob = "\n".join(L.text for L in lines if L.role.value == "content")
    assert "Printed for" not in content_blob
    assert "Page 26 of 26" not in content_blob

    entries = cluster_entries(lines, page_height=792.0)
    assert entries
    # Entry must not extend into footer band (low PDF y)
    main = max(entries, key=lambda e: len(e.text))
    assert main.bbox[1] > 60, f"entry into footer: {main.bbox}"
    assert "25-26485" in main.text
    assert "Printed for" not in main.text
    assert "Parameters" not in main.text


def test_same_time_slot_splits_by_docket(tmp_path: Path):
    """Many 01:30 PM hearings must be separate entries (not one mega-block)."""
    p = tmp_path / "stack.pdf"
    _cal_pdf(
        p,
        [
            ("01:30 PM", "25-24897", "Victoria Alexandria Ekstrom"),
            ("01:30 PM", "23-21941", "Opulent Vacations, Inc."),
            ("01:30 PM", "25-24390", "Kiley Jo Templeman"),
        ],
    )
    lines = extract_lines(p)
    entries = cluster_entries(lines, page_height=792.0)
    cases = set()
    for e in entries:
        cases |= e.cases
    assert "25-24897" in cases
    assert "23-21941" in cases
    assert "25-24390" in cases
    # Each primary docket should be its own entry
    primaries = []
    for e in entries:
        m = __import__("re").search(r"\b\d{2}-\d{3,6}\b", e.text)
        if m:
            primaries.append(m.group(0))
    assert primaries.count("25-24897") == 1
    assert primaries.count("23-21941") >= 1
    # No entry should own 3 different dockets
    assert all(len(e.cases) <= 2 for e in entries)


def test_same_docket_not_false_added(tmp_path: Path):
    """If 25-24897 exists on both sides, it must not become ADDED."""
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    _cal_pdf(
        old_p,
        [
            ("01:30 PM", "25-24812", "David Dalton"),
            ("01:30 PM", "25-24897", "Victoria Alexandria Ekstrom"),
            ("01:30 PM", "25-24390", "Kiley Jo Templeman"),
        ],
    )
    _cal_pdf(
        new_p,
        [
            ("01:30 PM", "25-24812", "David Dalton"),
            ("01:30 PM", "25-24897", "Victoria Alexandria Ekstrom"),
            ("01:30 PM", "25-24390", "Kiley Jo Templeman"),
            ("01:30 PM", "26-99999", "Brand New Hearing"),  # truly added
        ],
    )
    result = build_visual_diff(old_p, new_p, tmp_path / "vis_add")
    added_labels = " ".join(sc.get("label", "") + sc.get("callout", "") for sc in result.scenes if sc["kind"] == "added")
    assert "25-24897" not in added_labels
    assert result.entry_stats.get("added", 0) >= 1
    assert any("26-99999" in (sc.get("label") or "") for sc in result.scenes if sc["kind"] == "added")


def test_insertion_band_is_thin():
    from diffmind.visual.pdf_visual_diff import EntryUnit, _insertion_band

    prev = EntryUnit(
        page=0,
        lines=[],
        text="25-00001",
        fingerprint="a",
        bbox=(40, 100, 500, 140),
    )
    nxt = EntryUnit(
        page=0,
        lines=[],
        text="25-00002",
        fingerprint="b",
        bbox=(40, 400, 500, 440),  # large gap
    )
    band = _insertion_band(prev, nxt, (0, 0, 612, 792))
    assert (band[3] - band[1]) <= 28, band
    # Band sits near the following hearing, not filling 100→400
    assert band[1] >= 350


def test_describe_comment_change():
    from diffmind.visual.pdf_visual_diff import EntryUnit, describe_hearing_change
    from diffmind.visual.page_layers import PageRole

    old = EntryUnit(
        page=0,
        lines=[],
        text="02:00 PM\n25-02142\nMorrison tr v. Johnson\nComment: Reset from 06/16/2026 at 01:30 PM",
        fingerprint="x",
        bbox=(40, 100, 500, 160),
        role=PageRole.CONTENT,
    )
    new = EntryUnit(
        page=0,
        lines=[],
        text="02:00 PM\n25-02142\nMorrison tr v. Johnson\nStricken - Rescheduled\nComment: Reset for 09/30/2026 at 02:00 PM",
        fingerprint="y",
        bbox=(40, 100, 500, 180),
        role=PageRole.CONTENT,
    )
    headline, detail, bullets = describe_hearing_change(old, new)
    assert "Comment" in headline or "comment" in detail.lower() or any("Comment" in b for b in bullets)
    assert "25-02142" in headline
    assert bullets


def test_visual_diff_ignores_footer_noise(tmp_path: Path):
    """Same hearing content + different print footer must not become a hearing 'change'."""
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    _cal_pdf(
        old_p,
        [("02:00 PM", "25-26485", "Jason Michael Martinez")],
        with_footer=True,
        last_comment="Comment: Trustee withdrew the motion (gci 7/6/26)",
    )
    # New calendar: same content, different print stamp time in footer only
    c = canvas.Canvas(str(new_p), pagesize=letter)
    y = 720
    c.setFont("Helvetica", 11)
    c.drawString(72, y, "02:00 PM")
    y -= 14
    c.drawString(72, y, "25-26485")
    y -= 14
    c.drawString(72, y, "Jason Michael Martinez")
    y -= 14
    c.drawString(72, y, "Ch 7")
    y -= 14
    c.drawString(72, y, "Trustee: Jones tr")
    y -= 14
    c.drawString(72, y, "Comment: Trustee withdrew the motion (gci 7/6/26)")
    c.setFont("Helvetica", 8)
    c.drawString(72, 48, "Current as of 08/12/2026 at 9:00 AM")  # different stamp
    c.drawString(300, 48, "Printed for Thursday, August 13, 2026")
    c.drawString(480, 34, "Page 1 of 1")
    c.save()

    out = tmp_path / "vis"
    result = build_visual_diff(old_p, new_p, out)
    # Footer-only delta must not surface as entry change/remove/add
    assert result.entry_stats.get("changed", 0) == 0
    assert result.entry_stats.get("removed", 0) == 0
    assert result.entry_stats.get("added", 0) == 0
    # But layered meta should report template chrome change
    assert result.layers.get("template_changed") is True
    assert result.layers.get("template_only_delta") is True
    assert result.entry_stats["unchanged"] >= 1
    assert result.scenes == []


# --- Altered hearings must be reported as changed ---------------------------

_DOCKET = "26-00101"
_HEADER = f"01:30 PM {_DOCKET} Avery Placeholder"
_CONTROL = [
    "02:30 PM 26-00202 Blair Sample",
    "Matter: Status conference",
    "Comment: set at the request of counsel",
]
_LONG_HEARING = [
    _HEADER,
    "Matter: Motion for relief from the automatic stay regarding collateral",
    "Comment: the parties reported that discussions remain ongoing and that they",
    "expect to file a proposed stipulation before the next setting, and also that",
    "the request for interim relief was granted pending further order of court",
]


def _hearing_pdf(path: Path, hearings: list[list[str]]) -> None:
    """One drawn string per line; the first is 'time docket name'."""
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica", 11)
    y = 700
    for hearing in hearings:
        for line in hearing:
            c.drawString(72, y, line)
            y -= 14
        y -= 28
    c.save()


def _compare(tmp_path: Path, old: list[list[str]], new: list[list[str]]):
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    _hearing_pdf(old_p, old)
    _hearing_pdf(new_p, new)
    return build_visual_diff(old_p, new_p, tmp_path / "vis")


def _assert_one_change(result) -> str:
    """Exactly the altered hearing changed; returns its bullets joined."""
    stats = result.entry_stats
    assert stats["changed"] == 1, stats
    assert stats["unchanged"] == 1, stats
    assert stats["added"] == 0, stats
    assert stats["removed"] == 0, stats
    assert len(result.scenes) == 1, result.scenes
    scene = result.scenes[0]
    assert scene["kind"] == "changed"
    assert _DOCKET in scene["label"]
    return "\n".join(scene["bullets"])


def test_word_changed_after_160_chars(tmp_path: Path):
    altered = _LONG_HEARING[:-1] + [_LONG_HEARING[-1].replace("granted", "denied")]
    result = _compare(tmp_path, [_LONG_HEARING, _CONTROL], [altered, _CONTROL])

    # Precondition: the difference is invisible to the fingerprint
    pair = []
    for name in ("old.pdf", "new.pdf"):
        entries = cluster_entries(extract_lines(tmp_path / name))
        matches = [e for e in entries if _DOCKET in e.text]
        assert len(matches) == 1
        pair.append(matches[0])
    old_e, new_e = pair
    assert old_e.text[:160] == new_e.text[:160]
    assert old_e.fingerprint == new_e.fingerprint
    assert old_e.text != new_e.text

    bullets = _assert_one_change(result)
    assert "granted" in bullets
    assert "denied" in bullets


def test_stricken_line_added(tmp_path: Path):
    altered = _LONG_HEARING + ["Stricken from the calendar"]
    result = _compare(tmp_path, [_LONG_HEARING, _CONTROL], [altered, _CONTROL])
    assert len("\n".join(_LONG_HEARING)) > 160
    assert "Marked stricken on updated calendar" in _assert_one_change(result)


def test_comment_line_removed(tmp_path: Path):
    without = [_HEADER, "Matter: Motion to continue", "Trustee: Casey Example"]
    with_comment = without + ["Comment: debtor to supply records"]
    result = _compare(tmp_path, [with_comment, _CONTROL], [without, _CONTROL])
    bullets = _assert_one_change(result)
    assert any(b.startswith("Comment removed") for b in bullets.split("\n")), bullets


def test_one_word_added(tmp_path: Path):
    old = [_HEADER, "Matter: Motion to continue", "Trustee: Casey Example"]
    new = [_HEADER, "Matter: Amended Motion to continue", "Trustee: Casey Example"]
    result = _compare(tmp_path, [old, _CONTROL], [new, _CONTROL])
    assert "Amended" in _assert_one_change(result)


def test_spacing_and_case_only_is_unchanged(tmp_path: Path):
    old = [_HEADER, "Matter: Motion to continue", "Comment: debtor to supply records"]
    new = [
        "01:30 PM   26-00101   AVERY PLACEHOLDER",
        "MATTER:  motion   TO Continue",
        "comment:   Debtor to  SUPPLY records",
    ]
    result = _compare(tmp_path, [old, _CONTROL], [new, _CONTROL])
    stats = result.entry_stats
    assert stats["changed"] == 0, stats
    assert stats["added"] == 0, stats
    assert stats["removed"] == 0, stats
    assert stats["unchanged"] == 2, stats
    assert result.scenes == []


def _unit(text: str, *, bbox=(40, 100, 500, 160), fingerprint: str = "same"):
    from diffmind.visual.pdf_visual_diff import EntryUnit

    return EntryUnit(page=0, lines=[], text=text, fingerprint=fingerprint, bbox=bbox)


_BASE = f"{_HEADER}\nMatter: Motion to continue\nComment: debtor to supply records"


def _scenes(old, new):
    from diffmind.visual.pdf_visual_diff import build_scenes

    return build_scenes(old, new)


def test_build_scenes_equal_fingerprint_and_subset_text_is_changed():
    """Word-subset text scores 100 and the fingerprints match; still a change."""
    scenes, stats = _scenes([_unit(_BASE)], [_unit(_BASE + "\nrecords debtor")])
    assert stats["changed"] == 1, stats
    assert stats["unchanged"] == 0, stats
    assert [s.kind for s in scenes] == ["changed"]


def test_build_scenes_punctuation_difference_is_changed():
    scenes, stats = _scenes([_unit(_BASE)], [_unit(_BASE + ".")])
    assert stats["changed"] == 1, stats
    assert len(scenes) == 1


def test_build_scenes_wrapping_and_case_with_unequal_fingerprints_is_unchanged():
    rewrapped = _BASE.upper().replace("\n", "  ").replace("TO ", "TO\n")
    scenes, stats = _scenes(
        [_unit(_BASE, fingerprint="a")], [_unit(rewrapped, fingerprint="b")]
    )
    assert scenes == []
    assert stats == {**stats, "changed": 0, "unchanged": 1, "added": 0, "removed": 0}


@pytest.mark.parametrize("tall_side", ["old", "new"])
def test_build_scenes_tall_differing_pair_is_skipped(tall_side: str):
    tall = (40, 100, 500, 400)
    ok = (40, 100, 500, 160)
    old = _unit(_BASE, bbox=tall if tall_side == "old" else ok)
    new = _unit(_BASE + " promptly", bbox=tall if tall_side == "new" else ok)
    scenes, stats = _scenes([old], [new])
    assert scenes == []
    assert all(v == 0 for v in stats.values()), stats


def test_build_scenes_tall_identical_hearing_counts_unchanged():
    tall = (40, 100, 500, 400)
    scenes, stats = _scenes([_unit(_BASE, bbox=tall)], [_unit(_BASE, bbox=tall)])
    assert scenes == []
    assert stats["unchanged"] == 1, stats
    assert stats["changed"] == 0, stats


@pytest.mark.parametrize("suffix", ["", " revised"])
def test_build_scenes_non_hearing_pair_is_not_counted(suffix: str):
    text = "General courtroom procedures and seating information for visitors"
    scenes, stats = _scenes([_unit(text)], [_unit(text + suffix)])
    assert scenes == []
    assert all(v == 0 for v in stats.values()), stats


def test_build_scenes_empty_inputs():
    scenes, stats = _scenes([], [])
    assert scenes == []
    assert all(v == 0 for v in stats.values()), stats
