"""Tests for the DOCX loader: document order, merged cells and nested tables."""

import sys
from pathlib import Path

import docx
import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from diffmind.sources.base import SourceError
from diffmind.sources.docx_source import load_docx


def _load(doc, tmp_path: Path, **kwargs):
    path = tmp_path / "sample.docx"
    doc.save(path)
    return load_docx(path, **kwargs)


def _texts(result):
    return [b.text for b in result.blocks]


def _table(doc, rows):
    """Add a table filled from a list of equally long rows of strings."""
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    return table


def _nest(cell, rows):
    """Add a nested table filled with strings to a cell."""
    nested = cell.add_table(rows=len(rows), cols=len(rows[0]))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            nested.cell(r, c).text = value
    return nested


def _assert_output(result, expected):
    assert _texts(result) == expected
    assert result.full_text == "\n\n".join(expected)


# 1
def test_body_order_of_headings_paragraphs_and_table(tmp_path):
    doc = docx.Document()
    doc.add_heading("First Heading", level=1)
    doc.add_paragraph("Opening paragraph text.")
    _table(doc, [["Alpha", "Beta"], ["Gamma", "Delta"]])
    doc.add_heading("Second Heading", level=2)
    doc.add_paragraph("Closing paragraph text.")

    _assert_output(
        _load(doc, tmp_path),
        [
            "First Heading",
            "Opening paragraph text.",
            "Alpha | Beta",
            "Gamma | Delta",
            "Second Heading",
            "Closing paragraph text.",
        ],
    )


# 2
def test_two_tables_separated_by_paragraph(tmp_path):
    doc = docx.Document()
    _table(doc, [["First table cell"]])
    doc.add_paragraph("Paragraph in the middle.")
    _table(doc, [["Second table cell"]])

    _assert_output(
        _load(doc, tmp_path),
        ["First table cell", "Paragraph in the middle.", "Second table cell"],
    )


# 3
def test_horizontal_merge_output_once(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["", "", "Next cell value"]])
    table.cell(0, 0).text = "Merged heading value"
    table.cell(0, 0).merge(table.cell(0, 1))

    _assert_output(_load(doc, tmp_path), ["Merged heading value | Next cell value"])


# 4
def test_vertical_merge_output_once_in_first_row(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Merged down value", "Row one other"], ["", "Row two other"]])
    table.cell(0, 0).merge(table.cell(1, 0))

    _assert_output(
        _load(doc, tmp_path),
        ["Merged down value | Row one other", "Row two other"],
    )


def test_vertical_merge_over_three_rows_in_last_column(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Row one", "Tall merged value"], ["Row two", ""], ["Row three", ""]])
    table.cell(0, 1).merge(table.cell(2, 1))

    _assert_output(
        _load(doc, tmp_path),
        ["Row one | Tall merged value", "Row two", "Row three"],
    )


# 5
def test_block_merge_output_once(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["", "", "Side one"], ["", "", "Side two"], ["a", "b", "c"]])
    table.cell(0, 0).text = "Square merged value"
    table.cell(0, 0).merge(table.cell(1, 1))

    _assert_output(
        _load(doc, tmp_path),
        ["Square merged value | Side one", "Side two", "a | b | c"],
    )


# 6
def test_stacked_vertical_merges_each_output_once(tmp_path):
    doc = docx.Document()
    table = _table(
        doc,
        [
            ["Upper merge", "one value"],
            ["", "two value"],
            ["Lower merge", "three value"],
            ["", "four value"],
        ],
    )
    table.cell(0, 0).merge(table.cell(1, 0))
    table.cell(2, 0).merge(table.cell(3, 0))

    _assert_output(
        _load(doc, tmp_path),
        ["Upper merge | one value", "two value", "Lower merge | three value", "four value"],
    )


# 7
def test_orphan_continue_in_first_row_is_read(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Orphan continuation", "Other value"]])
    table.cell(0, 0)._tc.vMerge = "continue"

    _assert_output(_load(doc, tmp_path), ["Orphan continuation | Other value"])


def test_orphan_continue_below_unmerged_cell_is_read(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Plain top cell", "x"], ["Orphan lower cell", "y"]])
    table.rows[1]._tr.tc_lst[0].vMerge = "continue"

    _assert_output(_load(doc, tmp_path), ["Plain top cell | x", "Orphan lower cell | y"])


def test_orphan_continue_beside_a_merge_in_another_column_is_read(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Merged column", "plain"], ["", "Orphan in column two"]])
    table.cell(0, 0).merge(table.cell(1, 0))
    table.rows[1]._tr.tc_lst[1].vMerge = "continue"

    _assert_output(_load(doc, tmp_path), ["Merged column | plain", "Orphan in column two"])


def test_continue_column_counts_grid_span(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["", "", "Merged in third"], ["left", "middle", ""]])
    table.cell(0, 0).text = "Wide cell value"
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(0, 2).merge(table.cell(1, 2))
    # Text in a real continuation cell stays unread.
    table.rows[1]._tr.tc_lst[2].p_lst[0].add_r().text = "hidden"

    _assert_output(
        _load(doc, tmp_path),
        ["Wide cell value | Merged in third", "left | middle"],
    )


def test_continue_column_counts_grid_before(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["top left", "Merged middle", "top right"], ["", "", "low right"]])
    table.cell(0, 1).merge(table.cell(1, 1))
    tr = table.rows[1]._tr
    tr.tc_lst[1].p_lst[0].add_r().text = "hidden"
    tr.remove(tr.tc_lst[0])
    grid_before = OxmlElement("w:gridBefore")
    grid_before.set(qn("w:val"), "1")
    tr.get_or_add_trPr().append(grid_before)

    _assert_output(
        _load(doc, tmp_path),
        ["top left | Merged middle | top right", "low right"],
    )


# 8
def test_nested_table_follows_its_row_and_precedes_next(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Outer first", "Outer second"], ["Next row left", "Next row right"]])
    _nest(table.cell(0, 0), [["Inner one", "Inner two"], ["Inner three", "Inner four"]])

    _assert_output(
        _load(doc, tmp_path),
        [
            "Outer first | Outer second",
            "Inner one | Inner two",
            "Inner three | Inner four",
            "Next row left | Next row right",
        ],
    )


def test_nested_tables_in_cell_order_then_order_within_cell(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Left outer", "Right outer"], ["Last row", "end"]])
    _nest(table.cell(0, 1), [["Right nested"]])
    _nest(table.cell(0, 0), [["Left nested first"]])
    _nest(table.cell(0, 0), [["Left nested second"]])

    _assert_output(
        _load(doc, tmp_path),
        [
            "Left outer | Right outer",
            "Left nested first",
            "Left nested second",
            "Right nested",
            "Last row | end",
        ],
    )


# 9
def test_two_levels_of_nesting_output_once(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Level zero text"], ["Level zero tail"]])
    level_one = _nest(table.cell(0, 0), [["Level one text"], ["Level one tail"]])
    _nest(level_one.cell(0, 0), [["Level two text"]])

    _assert_output(
        _load(doc, tmp_path),
        [
            "Level zero text",
            "Level one text",
            "Level two text",
            "Level one tail",
            "Level zero tail",
        ],
    )


# 10
def test_nested_table_in_otherwise_empty_row(tmp_path):
    doc = docx.Document()
    table = doc.add_table(rows=1, cols=2)
    _nest(table.cell(0, 0), [["Only the nested text here"]])

    _assert_output(_load(doc, tmp_path), ["Only the nested text here"])


# 11 (behaviour)
def test_nested_table_in_vertically_merged_cell_output_once(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Merged owner", "row one"], ["", "row two"]])
    merged = table.cell(0, 0).merge(table.cell(1, 0))
    _nest(merged, [["Nested inside merge"]])

    _assert_output(
        _load(doc, tmp_path),
        ["Merged owner | row one", "Nested inside merge", "row two"],
    )


def test_merges_inside_nested_table(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Outer cell text"]])
    nested = _nest(table.cell(0, 0), [["", "", "n1"], ["a", "b", ""]])
    nested.cell(0, 0).text = "Inner wide"
    nested.cell(0, 0).merge(nested.cell(0, 1))
    nested.cell(0, 2).merge(nested.cell(1, 2))

    _assert_output(
        _load(doc, tmp_path),
        ["Outer cell text", "Inner wide | n1", "a | b"],
    )


# Criterion 11
def test_equal_text_is_never_deduplicated(tmp_path):
    doc = docx.Document()
    _table(doc, [["Repeated text", "Repeated text"], ["Repeated text", "Repeated text"]])

    _assert_output(_load(doc, tmp_path), ["Repeated text | Repeated text"] * 2)


# 12
def test_empty_cells_and_rows_are_dropped(tmp_path):
    doc = docx.Document()
    _table(
        doc,
        [
            ["", "  Kept value one  ", "   "],
            ["", "  ", "\t"],
            ["Kept value two", "", "Kept value three"],
        ],
    )

    _assert_output(
        _load(doc, tmp_path),
        ["Kept value one", "Kept value two | Kept value three"],
    )


def test_line_breaks_within_a_cell_are_kept(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["First line of cell", "other"]])
    table.cell(0, 0).add_paragraph("Second line of cell")

    _assert_output(
        _load(doc, tmp_path),
        ["First line of cell\nSecond line of cell | other"],
    )


# 13
def test_table_only_document_loads(tmp_path):
    doc = docx.Document()
    _table(doc, [["Only table content", "in this file"]])

    _assert_output(_load(doc, tmp_path), ["Only table content | in this file"])


# 14
def test_paragraph_attributes(tmp_path):
    doc = docx.Document()
    doc.add_heading("  A Heading Line  ", level=1)
    doc.add_paragraph("A plain paragraph.")
    mixed = doc.add_paragraph("Partly ")
    mixed.add_run("bold").bold = True
    doc.add_paragraph("")
    doc.add_paragraph("   ")

    result = _load(doc, tmp_path)

    assert [(b.text, b.font_size, b.is_bold, b.block_type, b.page) for b in result.blocks] == [
        ("A Heading Line", 14.0, True, "heading_candidate", 1),
        ("A plain paragraph.", 11.0, False, "text", 1),
        ("Partly bold", 11.0, True, "text", 1),
    ]
    assert result.full_text == "A Heading Line\n\nA plain paragraph.\n\nPartly bold"
    assert result.page_count == 1
    assert result.tables == []
    assert result.bookmarks == []


# 15
def test_table_block_attributes(tmp_path):
    doc = docx.Document()
    table = _table(doc, [["Bold cell content here", "second"]])
    table.cell(0, 0).paragraphs[0].runs[0].bold = True
    table.cell(0, 1).paragraphs[0].style = doc.styles["Heading 1"]
    _nest(table.cell(0, 0), [["Nested cell content"]])

    result = _load(doc, tmp_path)

    assert [(b.font_size, b.is_bold, b.block_type, b.page) for b in result.blocks] == [
        (11.0, False, "text", 1),
        (11.0, False, "text", 1),
    ]
    assert result.tables == []


# 16
def test_missing_file(tmp_path):
    with pytest.raises(SourceError) as exc:
        load_docx(tmp_path / "absent.docx")
    assert str(exc.value).startswith("Not a file: ")


def test_file_over_size_limit(tmp_path):
    doc = docx.Document()
    doc.add_paragraph("Enough made-up text to load fine.")
    with pytest.raises(SourceError) as exc:
        _load(doc, tmp_path, max_file_mb=0.0001)
    assert str(exc.value).startswith("DOCX exceeds max size 0.0001 MB (")


def test_invalid_docx(tmp_path):
    path = tmp_path / "broken.docx"
    path.write_bytes(b"this is not a zip archive")
    with pytest.raises(SourceError) as exc:
        load_docx(path)
    assert str(exc.value).startswith("Failed to open DOCX")


def test_too_little_text(tmp_path):
    doc = docx.Document()
    _table(doc, [["short"]])
    with pytest.raises(SourceError) as exc:
        _load(doc, tmp_path)
    assert str(exc.value) == "No extractable text in sample.docx"


def test_python_docx_missing(tmp_path, monkeypatch):
    path = tmp_path / "sample.docx"
    path.write_bytes(b"placeholder")
    monkeypatch.setitem(sys.modules, "docx", None)
    with pytest.raises(SourceError) as exc:
        load_docx(path)
    assert str(exc.value) == "python-docx is not installed"


# 17
@pytest.mark.parametrize(
    ("title", "expected"),
    [("Quarterly Planning Notes", "Quarterly Planning Notes"), ("Untitled", None)],
)
def test_metadata_title(tmp_path, title, expected):
    doc = docx.Document()
    doc.core_properties.title = title
    doc.add_paragraph("Enough made-up text to load fine.")

    assert _load(doc, tmp_path).metadata_title == expected
