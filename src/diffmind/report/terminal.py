from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from diffmind.models.delta import ChangeReport
from diffmind.models.memory import ImpactHint


def render_report(report: ChangeReport, console: Console | None = None) -> None:
    console = console or Console()
    console.print(
        Panel(
            report.executive_summary,
            title="DiffMind Change Report",
            subtitle=f"old={report.old_memory_id} → new={report.new_memory_id or '?'}",
        )
    )
    if report.identity_warning:
        console.print(
            f"[yellow]⚠ Identity warning[/] similarity={report.fingerprint_similarity}"
        )
    for w in report.warnings:
        console.print(f"[dim]{w}[/]")

    if report.narrative_sections:
        console.print()
        for ns in report.narrative_sections:
            console.print(f"[bold]{ns.heading}[/]")
            for b in ns.bullets:
                console.print(f"  • {b}")

    if not report.changes:
        console.print("[green]No changes detected.[/]")
        return

    console.print()
    table = Table(show_header=True, header_style="bold")
    table.add_column("Impact", width=10)
    table.add_column("Class", width=16)
    table.add_column("Change")
    table.add_column("Before → After", overflow="fold")

    impact_style = {
        ImpactHint.CRITICAL: "bold red",
        ImpactHint.HIGH: "red",
        ImpactHint.MEDIUM: "yellow",
        ImpactHint.LOW: "dim",
        ImpactHint.UNKNOWN: "dim",
    }

    for c in report.changes:
        style = impact_style.get(c.impact, "")
        ba = ""
        if c.before or c.after:
            ba = f"{c.before or '—'} → {c.after or '—'}"
        table.add_row(
            f"[{style}]{c.impact.value}[/]",
            c.change_class.value,
            c.title,
            ba,
        )
    console.print(table)
    console.print(
        f"[dim]stats={report.stats} unchanged_sections={report.unchanged_section_count} "
        f"llm_used={report.llm_used}[/]"
    )
