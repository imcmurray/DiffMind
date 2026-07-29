from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from diffmind.visual.pdf_visual_diff import build_visual_diff, cluster_entries, extract_lines


def _cal_pdf(path: Path, entries: list[tuple[str, str, str]]) -> None:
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
        y -= 28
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
