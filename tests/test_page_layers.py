from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from diffmind.visual.page_layers import (
    FOOTER_ZONE,
    PageRole,
    build_layer_snapshot,
    classify_line,
    diff_layers,
)
from diffmind.visual.pdf_visual_diff import build_visual_diff, cluster_entries, extract_lines


def test_classify_roles():
    assert classify_line("02:00 PM") == PageRole.CONTENT
    assert classify_line("25-26485 Jason Michael Martinez") == PageRole.CONTENT
    assert classify_line("Stricken from the calendar") == PageRole.CONTENT
    assert classify_line("Comment: Trustee withdrew the motion") == PageRole.CONTENT
    assert classify_line("Page 26 of 26") == PageRole.TEMPLATE
    assert classify_line("Printed for Wednesday, August 12, 2026") == PageRole.TEMPLATE
    assert classify_line("Current as of 07/28/2026 at 3:38 PM") == PageRole.TEMPLATE
    assert classify_line("Parameters: Show Stricken, Show Watermark") == PageRole.TEMPLATE
    assert classify_line("Time") == PageRole.STRUCTURE
    assert classify_line("Case Number") == PageRole.STRUCTURE
    # Geometric footer without docket
    assert (
        classify_line("Some footer bit", y_mid=770, page_height=792) == PageRole.TEMPLATE
    )


def _hearing_pdf(path: Path, *, footer_stamp: str, comment: str) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    y = 720
    c.setFont("Helvetica-Bold", 12)
    c.drawString(72, y, "Anticipated Hearings — Judge Test")
    y -= 28
    c.setFont("Helvetica", 11)
    c.drawString(72, y, "02:00 PM")
    y -= 14
    c.drawString(72, y, "25-26485")
    y -= 14
    c.drawString(72, y, "Jason Michael Martinez")
    y -= 14
    c.drawString(72, y, "Ch 13")
    y -= 14
    c.drawString(72, y, "Trustee: Jenkins tr")
    y -= 14
    c.drawString(72, y, comment)
    c.setFont("Helvetica", 8)
    c.drawString(72, 48, footer_stamp)
    c.drawString(300, 48, "Printed for Wednesday, August 12, 2026")
    c.drawString(72, 34, "Parameters: Show Stricken, Show Watermark")
    c.drawString(480, 34, "Page 1 of 1")
    c.save()


def test_extract_keeps_layers_separately(tmp_path: Path):
    p = tmp_path / "cal.pdf"
    _hearing_pdf(
        p,
        footer_stamp="Current as of 07/28/2026 at 3:38 PM",
        comment="Comment: Trustee withdrew the motion",
    )
    all_lines = extract_lines(p, content_only=False)
    roles = {L.role for L in all_lines}
    assert PageRole.CONTENT in roles
    assert PageRole.TEMPLATE in roles

    content = [L for L in all_lines if L.role == PageRole.CONTENT]
    template = [L for L in all_lines if L.role == PageRole.TEMPLATE]
    assert any("25-26485" in L.text for L in content)
    assert any("Printed for" in L.text for L in template)
    assert not any("Printed for" in L.text for L in content)

    entries = cluster_entries(all_lines, page_height=792.0)
    assert entries
    blob = "\n".join(e.text for e in entries)
    assert "25-26485" in blob
    assert "Printed for" not in blob
    assert "Page 1 of 1" not in blob
    # Footer band is the bottom ~10% of the page (PDF y near 0)
    last = max(entries, key=lambda e: e.bbox[3] - e.bbox[1])  # tallest / main entry
    assert last.bbox[1] > 792 * FOOTER_ZONE * 0.5, f"entry into footer: {last.bbox}"
    assert "Parameters" not in last.text


def test_template_only_delta_no_hearing_scenes(tmp_path: Path):
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    comment = "Comment: Trustee withdrew the motion (gci 7/6/26)"
    _hearing_pdf(old_p, footer_stamp="Current as of 07/28/2026 at 3:38 PM", comment=comment)
    _hearing_pdf(new_p, footer_stamp="Current as of 08/12/2026 at 9:00 AM", comment=comment)

    out = tmp_path / "vis"
    result = build_visual_diff(old_p, new_p, out)
    assert result.entry_stats.get("changed", 0) == 0
    assert result.entry_stats.get("removed", 0) == 0
    assert result.entry_stats.get("added", 0) == 0
    assert result.layers
    assert result.layers["template_changed"] is True
    assert result.layers["template_only_delta"] is True
    assert result.layers["content_changed"] is False
    fields = {f["field"] for f in result.layers["template_field_changes"]}
    assert "current_as_of" in fields or "template_text" in fields or "printed_for" in fields
    assert "template-only" in result.summary.lower() or "chrome" in result.summary.lower()


def test_content_change_still_scenes(tmp_path: Path):
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    _hearing_pdf(
        old_p,
        footer_stamp="Current as of 07/28/2026 at 3:38 PM",
        comment="Comment: Reset from 06/16/2026 at 01:30 PM",
    )
    _hearing_pdf(
        new_p,
        footer_stamp="Current as of 07/28/2026 at 3:38 PM",
        comment="Comment: Reset for 09/30/2026 at 02:00 PM",
    )
    result = build_visual_diff(old_p, new_p, tmp_path / "vis2")
    assert result.entry_stats.get("changed", 0) >= 1
    assert result.scenes
    assert result.layers.get("content_changed") is True


def test_layer_snapshot_fields():
    class L:
        def __init__(self, text, role):
            self.text = text
            self.role = role
            self.y_mid = 100

    lines = [
        L("Printed for Wednesday, August 12, 2026", PageRole.TEMPLATE),
        L("Current as of 07/28/2026 at 3:38 PM", PageRole.TEMPLATE),
        L("Page 26 of 26", PageRole.TEMPLATE),
        L("02:00 PM", PageRole.CONTENT),
        L("25-26485", PageRole.CONTENT),
    ]
    snap = build_layer_snapshot(lines)
    assert snap.template_fields.get("printed_for")
    assert snap.template_fields.get("current_as_of")
    assert snap.template_fields.get("page_of") == "26 of 26"
    assert snap.content_line_count == 2
    assert snap.template_line_count == 3

    snap2 = build_layer_snapshot(
        [
            L("Printed for Thursday, August 13, 2026", PageRole.TEMPLATE),
            L("Current as of 08/12/2026 at 9:00 AM", PageRole.TEMPLATE),
            L("Page 26 of 26", PageRole.TEMPLATE),
            L("02:00 PM", PageRole.CONTENT),
            L("25-26485", PageRole.CONTENT),
        ]
    )
    d = diff_layers(snap, snap2)
    assert d.template_changed
    assert not d.content_changed
    assert d.template_only_delta
