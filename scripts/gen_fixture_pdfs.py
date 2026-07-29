#!/usr/bin/env python3
"""Generate synthetic policy PDFs for DiffMind acceptance tests."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def write_pdf(path: Path, lines: list[str], *, title: str = "Court Filing Policy") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(title)
    width, height = letter
    y = height - 72
    c.setFont("Helvetica-Bold", 16)
    for i, line in enumerate(lines):
        if line.startswith("# "):
            if y < 100:
                c.showPage()
                y = height - 72
            c.setFont("Helvetica-Bold", 14)
            c.drawString(72, y, line[2:])
            y -= 22
            c.setFont("Helvetica", 11)
        elif line.startswith("## "):
            if y < 100:
                c.showPage()
                y = height - 72
            c.setFont("Helvetica-Bold", 12)
            c.drawString(72, y, line[3:])
            y -= 18
            c.setFont("Helvetica", 11)
        else:
            if y < 72:
                c.showPage()
                y = height - 72
                c.setFont("Helvetica", 11)
            # wrap naive
            while len(line) > 90:
                c.drawString(72, y, line[:90])
                line = line[90:]
                y -= 14
            c.drawString(72, y, line)
            y -= 14
    c.save()


POLICY_V1 = [
    "# Court Filing Policy",
    "1. Purpose",
    "This policy governs electronic filing in the district.",
    "2. Deadlines",
    "Responses must be filed within 14 days of service.",
    "The fee for late filing is $350.",
    "Effective date: March 15, 2026.",
    "3. Fax Filing",
    "Fax filing is permitted for emergency motions only.",
    "Parties must retain the fax confirmation sheet.",
    "4. Service",
    "Service by mail remains acceptable under local rules.",
]

POLICY_V2 = [
    "# Court Filing Policy",
    "1. Purpose",
    "This policy governs electronic filing in the district.",
    "2. Deadlines",
    "Responses must be filed within 21 days of service.",
    "The fee for late filing is $400.",
    "Effective date: April 1, 2026.",
    "4. Service",
    "Service by mail remains acceptable under local rules.",
    "5. Electronic Service",
    "Electronic Service through CM/ECF is preferred for all counsel.",
    "Unrepresented parties may continue paper service.",
]


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "pdfs"
    write_pdf(root / "policy_v1.pdf", POLICY_V1, title="Court Filing Policy")
    write_pdf(root / "policy_v2.pdf", POLICY_V2, title="Court Filing Policy")
    write_pdf(
        root / "flat_policy.pdf",
        [
            "Court Filing Policy",
            "Responses must be filed within 14 days of service.",
            "The fee for late filing is $350.",
        ],
        title="Flat Policy",
    )
    # empty-ish
    write_pdf(root / "empty_like.pdf", [" "], title="")
    print(f"Wrote fixtures under {root}")


if __name__ == "__main__":
    main()
