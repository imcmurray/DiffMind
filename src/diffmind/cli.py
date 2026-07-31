from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from diffmind import __version__
from diffmind.compare.pipeline import compare_memories
from diffmind.config import (
    DEFAULT_API_BASE,
    DEFAULT_API_MODEL,
    merge_settings,
    redact_settings_dict,
    write_config_value,
)
from diffmind.extract.pymupdf_extractor import EmptyPDFError
from diffmind.llm.factory import resolve_client
from diffmind.memory.builder import build_memory
from diffmind.memory.enrich import enrich_memory
from diffmind.report.terminal import render_report
from diffmind.store.filesystem import MemoryStore
from diffmind.util.logging import setup_logging

app = typer.Typer(
    name="diffmind",
    help="Local-first semantic PDF memory and comparison.",
    no_args_is_help=True,
)
console = Console(stderr=False)
err_console = Console(stderr=True)

config_app = typer.Typer(help="Show or set local configuration.")
app.add_typer(config_app, name="config")


def _exit_empty() -> None:
    raise typer.Exit(code=2)


def _exit_corrupt() -> None:
    raise typer.Exit(code=3)


@app.callback()
def main(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logging"),
) -> None:
    setup_logging(verbose)


@app.command()
def version() -> None:
    """Print version."""
    console.print(__version__)


@app.command()
def doctor(
    store: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    """Check installation and store readiness."""
    settings = merge_settings(store=store)
    home = settings.ensure_home()
    ok = True
    console.print(f"[bold]DiffMind[/] v{__version__}")
    console.print(f"  store:     {home}")
    console.print(f"  provider:  {settings.provider or 'session (default when --llm)'}")
    console.print(f"  api_key:   {'set' if settings.api_key else 'not set'}")
    console.print(f"  base_url:  {settings.base_url or DEFAULT_API_BASE}")
    console.print(f"  model:     {settings.model or DEFAULT_API_MODEL}")
    try:
        import fitz  # noqa: F401
        console.print("  pymupdf:   ok")
    except Exception as e:
        console.print(f"  pymupdf:   [red]fail[/] {e}")
        ok = False
    try:
        from rapidfuzz import fuzz  # noqa: F401
        console.print("  rapidfuzz: ok")
    except Exception as e:
        console.print(f"  rapidfuzz: [red]fail[/] {e}")
        ok = False
    pending = list((home / "session_llm" / "pending").glob("*.json"))
    console.print(f"  session pending requests: {len(pending)}")
    ms = MemoryStore(home)
    console.print(f"  memories:  {len(ms.list())}")
    if ok:
        console.print("[green]Ready.[/] Try: [cyan]diffmind demo[/]")
    else:
        console.print("[red]Fix dependency issues above.[/]")
        raise typer.Exit(1)


@app.command()
def demo(
    store: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    """Run the built-in policy v1→v2 demo (offline, no API key needed)."""
    fixtures = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "pdfs"
    v1 = fixtures / "policy_v1.pdf"
    v2 = fixtures / "policy_v2.pdf"
    if not v1.is_file():
        err_console.print("Fixtures missing — run: uv run python scripts/gen_fixture_pdfs.py")
        raise typer.Exit(1)

    settings = merge_settings(store=store)
    # use isolated demo store under home if not specified
    if store is None:
        demo_home = settings.resolved_home() / "demo"
        settings = merge_settings(store=demo_home)
    home = settings.ensure_home()
    ms = MemoryStore(home)

    console.print("[bold]DiffMind demo[/] — Court Filing Policy v1 → v2 (offline)\n")
    mem = build_memory(v1, max_section_chars=settings.max_section_chars, no_llm=True)
    ms.save(mem, source_pdf=v1)
    console.print(f"Ingested v1 → memory [cyan]{mem.meta.memory_id}[/]")
    console.print(f"  sections={len(mem.sections)} facts={len(mem.fact_ledger)} strategy={mem.meta.outline_strategy}")

    new_mem = build_memory(v2, max_section_chars=settings.max_section_chars, no_llm=True)
    report = compare_memories(
        mem,
        new_mem,
        align_min_score=settings.align_min_score,
        identity_warn_threshold=settings.identity_warn_threshold,
        force=True,
        llm_client=None,
    )
    render_report(report, console)
    console.print(
        f"\n[green]Demo complete.[/] Memory kept at [dim]{home}[/]\n"
        f"Your turn:\n"
        f"  [cyan]diffmind ingest your.pdf --store {home}[/]\n"
        f"  [cyan]diffmind compare {mem.meta.memory_id} your-v2.pdf --store {home} --force[/]"
    )


@app.command()
def ingest(
    document: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    title: Optional[str] = typer.Option(None, "--title"),
    store: Optional[Path] = typer.Option(None, "--store", help="Override store root"),
    no_llm: bool = typer.Option(True, "--no-llm/--llm", help="Structure-only (default) or enable LLM enrich"),
    keep_raw: bool = typer.Option(False, "--keep-raw"),
    provider: Optional[str] = typer.Option(None, "--provider", help="session|api"),
    model: Optional[str] = typer.Option(None, "--model"),
    force_new: bool = typer.Option(False, "--force-new", help="Skip content_hash idempotency"),
    require_llm: bool = typer.Option(False, "--require-llm"),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable result on stdout"),
) -> None:
    """Ingest a PDF into a stored memory."""
    settings = merge_settings(store=store, provider=provider, model=model)
    settings.ensure_home()
    ms = MemoryStore(settings.resolved_home())

    try:
        mem = build_memory(
            document,
            max_pages=settings.max_pages,
            max_file_mb=settings.max_file_mb,
            max_section_chars=settings.max_section_chars,
            keep_raw=keep_raw,
            no_llm=True,
        )
    except EmptyPDFError as e:
        err_console.print(f"[red]Empty or scan-only PDF:[/] {e}")
        _exit_empty()
    except Exception as e:
        err_console.print(f"[red]Ingest failed:[/] {e}")
        raise typer.Exit(code=1) from e

    if title:
        mem.profile.title = title
        mem.profile.title_source = "filename"

    client = None
    if not no_llm:
        try:
            # short timeout for session so CLI doesn't hang forever if agent offline
            if (settings.provider or "session") == "session" and not settings.api_key:
                settings = settings.model_copy(update={"session_timeout_s": min(settings.session_timeout_s, 30)})
            client = resolve_client(settings, no_llm=False)
        except Exception as e:
            if require_llm:
                err_console.print(f"[red]LLM required:[/] {e}")
                raise typer.Exit(code=4) from e
            err_console.print(f"[yellow]LLM unavailable ({e}); structure-only.[/]")
            client = None
        if client is not None:
            try:
                err_console.print(f"[dim]Enriching via {client.provider_name}…[/]")
                mem = enrich_memory(mem, client)
            except Exception as e:
                if require_llm:
                    err_console.print(f"[red]Enrich failed:[/] {e}")
                    raise typer.Exit(code=4) from e
                err_console.print(f"[yellow]Enrich failed ({e}); keeping structure-only.[/]")

    if not force_new:
        existing = ms.find_by_content_hash(mem.meta.content_hash)
        if existing and existing.meta.enrich_mode == mem.meta.enrich_mode:
            err_console.print(
                f"[yellow]Identical content already stored as[/] {existing.meta.memory_id} "
                f"(use --force-new to store again)"
            )
            if as_json:
                print(
                    json.dumps(
                        {
                            "memory_id": existing.meta.memory_id,
                            "content_hash": existing.meta.content_hash,
                            "deduped": True,
                        }
                    )
                )
            else:
                console.print(existing.meta.memory_id)
            return

    path = ms.save(mem, source_pdf=document)
    if as_json:
        print(
            json.dumps(
                {
                    "memory_id": mem.meta.memory_id,
                    "path": str(path),
                    "content_hash": mem.meta.content_hash,
                    "sections": len(mem.sections),
                    "facts": len(mem.fact_ledger),
                    "outline_strategy": mem.meta.outline_strategy,
                    "enrich_mode": mem.meta.enrich_mode,
                }
            )
        )
    else:
        console.print(f"[green]Stored memory[/] {mem.meta.memory_id}")
        console.print(f"  title:     {mem.profile.title}")
        console.print(f"  sections:  {len(mem.sections)}")
        console.print(f"  facts:     {len(mem.fact_ledger)}")
        console.print(f"  strategy:  {mem.meta.outline_strategy}")
        console.print(f"  enrich:    {mem.meta.enrich_mode}")
        console.print(f"  path:      {path}")


@app.command()
def compare(
    old: str = typer.Argument(..., help="Old memory_id"),
    new: str = typer.Argument(..., help="New PDF path OR memory_id"),
    store: Optional[Path] = typer.Option(None, "--store"),
    out: Optional[Path] = typer.Option(None, "--out", help="Write report.md or report.json"),
    no_llm: bool = typer.Option(True, "--no-llm/--llm", help="Offline (default) or enable LLM semantic"),
    require_llm: bool = typer.Option(False, "--require-llm"),
    force: bool = typer.Option(False, "--force", help="Compare even if identity warning"),
    save_new: bool = typer.Option(False, "--save-new", help="Persist new PDF memory"),
    provider: Optional[str] = typer.Option(None, "--provider"),
    model: Optional[str] = typer.Option(None, "--model"),
) -> None:
    """Compare old memory to a new PDF or another memory."""
    settings = merge_settings(store=store, provider=provider, model=model)
    settings.ensure_home()
    ms = MemoryStore(settings.resolved_home())

    try:
        old_mem = ms.load(old)
    except FileNotFoundError as e:
        err_console.print(f"[red]{e}[/]")
        raise typer.Exit(code=1) from e
    except ValueError as e:
        err_console.print(f"[red]Corrupt memory:[/] {e}")
        _exit_corrupt()

    new_path = Path(new)
    if new_path.is_file() and new_path.suffix.lower() == ".pdf":
        try:
            new_mem = build_memory(
                new_path,
                max_pages=settings.max_pages,
                max_file_mb=settings.max_file_mb,
                max_section_chars=settings.max_section_chars,
                no_llm=True,
            )
        except EmptyPDFError as e:
            err_console.print(f"[red]Empty or scan-only PDF:[/] {e}")
            _exit_empty()
        if save_new:
            ms.save(new_mem, source_pdf=new_path)
            err_console.print(f"[dim]Saved new memory {new_mem.meta.memory_id}[/]")
    else:
        try:
            new_mem = ms.load(new)
        except FileNotFoundError:
            err_console.print(f"[red]New side not found as PDF or memory_id:[/] {new}")
            raise typer.Exit(code=1)
        except ValueError as e:
            err_console.print(f"[red]Corrupt memory:[/] {e}")
            _exit_corrupt()

    if require_llm and no_llm:
        err_console.print("[red]--require-llm conflicts with --no-llm[/]")
        raise typer.Exit(code=4)

    client = None
    if not no_llm:
        try:
            if (settings.provider or "session") == "session" and not settings.api_key:
                settings = settings.model_copy(update={"session_timeout_s": min(settings.session_timeout_s, 30)})
            client = resolve_client(settings, no_llm=False)
        except Exception as e:
            if require_llm:
                err_console.print(f"[red]LLM required:[/] {e}")
                raise typer.Exit(code=4) from e
            err_console.print(f"[yellow]LLM unavailable ({e}); offline compare.[/]")

    try:
        report = compare_memories(
            old_mem,
            new_mem,
            align_min_score=settings.align_min_score,
            identity_warn_threshold=settings.identity_warn_threshold,
            force=force,
            llm_client=client,
            require_llm=require_llm,
        )
    except RuntimeError as e:
        err_console.print(f"[red]{e}[/]")
        raise typer.Exit(code=4) from e

    if report.identity_warning and not force:
        err_console.print(
            f"[yellow]Identity warning[/] similarity={report.fingerprint_similarity:.2f}. "
            "Showing report anyway; pass --force to acknowledge."
        )

    render_report(report, console)

    if out:
        if out.suffix.lower() == ".json":
            out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        else:
            lines = [
                "# DiffMind Report",
                "",
                f"**Old:** {report.old_memory_id}",
                f"**New:** {report.new_memory_id}",
                f"**Similarity:** {report.fingerprint_similarity}",
                "",
                "## Summary",
                "",
                report.executive_summary,
                "",
            ]
            for ns in report.narrative_sections:
                lines.append(f"## {ns.heading}")
                lines.append("")
                for b in ns.bullets:
                    lines.append(f"- {b}")
                lines.append("")
            lines.append("## All changes")
            lines.append("")
            for c in report.changes:
                lines.append(f"### [{c.impact.value}] {c.title}")
                lines.append(f"- class: `{c.change_class.value}`")
                if c.before or c.after:
                    lines.append(f"- before: {c.before}")
                    lines.append(f"- after: {c.after}")
                if c.description:
                    lines.append(f"- {c.description}")
                lines.append("")
            out.write_text("\n".join(lines), encoding="utf-8")
        err_console.print(f"[dim]Wrote {out}[/]")


@app.command("list")
def list_cmd(
    store: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    """List stored memories."""
    settings = merge_settings(store=store)
    settings.ensure_home()
    ms = MemoryStore(settings.resolved_home())
    rows = ms.list()
    if not rows:
        console.print("[dim]No memories stored.[/]")
        return
    table = Table(title="DiffMind memories")
    table.add_column("ID")
    table.add_column("Title")
    table.add_column("Pages")
    table.add_column("Created")
    for r in rows:
        table.add_row(
            r.get("memory_id", ""),
            r.get("title") or "",
            str(r.get("page_count") or ""),
            (r.get("created_at") or "")[:19],
        )
    console.print(table)


@app.command()
def show(
    memory_id: str = typer.Argument(...),
    store: Optional[Path] = typer.Option(None, "--store"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show a memory summary."""
    settings = merge_settings(store=store)
    ms = MemoryStore(settings.resolved_home())
    try:
        mem = ms.load(memory_id)
    except FileNotFoundError as e:
        err_console.print(f"[red]{e}[/]")
        raise typer.Exit(code=1) from e
    except ValueError as e:
        err_console.print(f"[red]{e}[/]")
        _exit_corrupt()

    if as_json:
        print(mem.model_dump_json(indent=2))
        return
    console.print(f"[bold]{mem.profile.title}[/] ({mem.meta.memory_id})")
    console.print(f"  pages:     {mem.meta.page_count}")
    console.print(f"  sections:  {len(mem.sections)}")
    console.print(f"  facts:     {len(mem.fact_ledger)}")
    console.print(f"  strategy:  {mem.meta.outline_strategy}")
    console.print(f"  enrich:    {mem.meta.enrich_mode}")
    console.print(f"  hash:      {mem.meta.content_hash[:16]}…")
    console.print(f"  summary:   {mem.profile.human_summary[:300]}")
    console.print("  outline:")
    for s in sorted(mem.sections.values(), key=lambda x: x.order_index):
        console.print(f"    [{s.section_id}] {s.title} ({s.text_char_count} chars, {len(s.fact_ids)} facts)")


@app.command()
def delete(
    memory_id: str = typer.Argument(...),
    store: Optional[Path] = typer.Option(None, "--store"),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """Delete a stored memory."""
    if not yes:
        confirm = typer.confirm(f"Delete memory {memory_id}?")
        if not confirm:
            raise typer.Abort()
    settings = merge_settings(store=store)
    ms = MemoryStore(settings.resolved_home())
    ms.delete(memory_id)
    console.print(f"Deleted {memory_id}")


@config_app.command("show")
def config_show(store: Optional[Path] = typer.Option(None, "--store")) -> None:
    settings = merge_settings(store=store)
    console.print_json(data=redact_settings_dict(settings))


@config_app.command("set")
def config_set(
    key: str = typer.Argument(...),
    value: str = typer.Argument(...),
    store: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    settings = merge_settings(store=store)
    home = settings.ensure_home()
    write_config_value(home, key, value)
    console.print(f"Set {key}")


@config_app.command("set-api-key")
def config_set_api_key(
    store: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    """Store API key for provider=api (mode 0600). Prefer DIFFMIND_API_KEY when possible."""
    key = typer.prompt("API key", hide_input=True)
    if not key.strip():
        raise typer.Abort()
    settings = merge_settings(store=store)
    home = settings.ensure_home()
    write_config_value(home, "api_key", key.strip())
    write_config_value(home, "provider", "api")
    console.print("API key saved; provider set to api")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8787, "--port"),
    store: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    """Start the local DiffMind web UI (http://127.0.0.1:8787)."""
    import uvicorn

    settings = merge_settings(store=store)
    settings.ensure_home()
    # Configure app factory with store via env for the imported module
    import os

    os.environ["DIFFMIND_HOME"] = str(settings.resolved_home())
    err_console.print(f"[green]DiffMind web UI[/] → [cyan]http://{host}:{port}/[/]")
    err_console.print(f"[dim]store={settings.resolved_home()}[/]")
    uvicorn.run(
        "diffmind.web.app:create_app",
        factory=True,
        host=host,
        port=port,
        log_level="info",
    )


@app.command()
def candidates(
    paths: list[Path] = typer.Argument(
        ...,
        help="Resume files and/or directories (PDF, DOCX, TXT, MD)",
    ),
    out: Path = typer.Option(
        Path("./candidate-corpus"),
        "--out",
        "-o",
        help="Output directory for corpus artifacts",
    ),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive", help="Scan subdirs"),
    vacancy: Optional[Path] = typer.Option(
        None,
        "--vacancy",
        "-V",
        help="Vacancy announcement / job posting (PDF, DOCX, TXT, MD) — enables scoring",
    ),
    job: Optional[Path] = typer.Option(
        None,
        "--job",
        help="Alias for --vacancy (job description file)",
    ),
    job_text: Optional[str] = typer.Option(
        None,
        "--job-text",
        help="Inline vacancy / job description text (enables scoring)",
    ),
    include_raw: bool = typer.Option(
        False,
        "--include-raw",
        help="Include raw resume excerpts in llm_pack.md (larger)",
    ),
    formats: str = typer.Option(
        "json,md,llm,rankings",
        "--formats",
        help="Comma-separated: json, md, llm, rankings",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print corpus JSON to stdout"),
    max_pages: int = typer.Option(20, "--max-pages", help="Max PDF pages per resume/vacancy"),
) -> None:
    """Normalize resumes into an LLM-ready corpus; optionally rate against a vacancy.

    Examples:
      diffmind candidates ./resumes/ -o ./corpus
      diffmind candidates ./resumes/ --vacancy ./announcement.pdf -o ./corpus
      diffmind candidates a.pdf b.docx --job-text "Senior Python engineer, 5+ years, AWS"
    """
    from diffmind.candidates.pipeline import build_and_export
    from diffmind.sources.base import SourceError

    if not paths:
        err_console.print("[red]Provide at least one file or directory.[/]")
        raise typer.Exit(1)

    fmt_set = {f.strip().lower() for f in formats.split(",") if f.strip()}
    allowed = {"json", "md", "llm", "rankings"}
    bad = fmt_set - allowed
    if bad:
        err_console.print(
            f"[red]Unknown formats:[/] {', '.join(sorted(bad))} (use json,md,llm,rankings)"
        )
        raise typer.Exit(1)
    if not fmt_set:
        fmt_set = allowed

    vacancy_path = vacancy or job
    if vacancy_path is not None:
        vp = Path(vacancy_path).expanduser()
        if not vp.is_file():
            err_console.print(f"[red]Vacancy file not found:[/] {vp}")
            raise typer.Exit(1)
        vacancy_path = vp

    try:
        corpus, written = build_and_export(
            list(paths),
            out,
            recursive=recursive,
            max_pages=max_pages,
            include_raw_in_llm_pack=include_raw,
            vacancy_path=vacancy_path,
            vacancy_text=job_text,
            job_context=job_text,
            formats=fmt_set,
        )
    except SourceError as e:
        err_console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from e

    if as_json:
        print(corpus.model_dump_json(indent=2))
        return

    console.print(
        f"[green]Candidate corpus[/] [cyan]{corpus.corpus_id}[/]  "
        f"ok={corpus.candidate_count}  failed={corpus.failed_count}"
        + (f"  rated={len(corpus.ratings)}" if corpus.ratings else "")
    )
    if corpus.vacancy is not None:
        v = corpus.vacancy
        console.print(
            f"  [bold]Vacancy:[/] {v.title or '(untitled)'}  "
            f"skills={len(v.required_skills)}  "
            f"years={v.required_years if v.required_years is not None else '—'}"
        )
    if corpus.notes:
        for n in corpus.notes:
            console.print(f"  [yellow]note:[/] {n}")

    if corpus.ratings:
        table = Table(title="Rankings (offline)")
        table.add_column("#", style="dim")
        table.add_column("Score")
        table.add_column("Band")
        table.add_column("Name")
        table.add_column("Matched")
        table.add_column("Missing")
        table.add_column("Source")
        for r in corpus.ratings:
            score_style = (
                "green"
                if r.overall_score >= 80
                else "yellow"
                if r.overall_score >= 60
                else "white"
                if r.overall_score >= 40
                else "red"
            )
            table.add_row(
                str(r.rank),
                f"[{score_style}]{r.overall_score:.0f}[/]",
                r.band,
                r.full_name or "—",
                ", ".join(r.required_skills_matched[:4]) or "—",
                ", ".join(r.required_skills_missing[:4]) or "—",
                r.source_name,
            )
        console.print(table)
        # Show top rationale
        top = corpus.ratings[0]
        console.print(f"\n[bold]Top pick:[/] {top.full_name or top.candidate_id}")
        console.print(f"  {top.rationale}")
    else:
        table = Table(title="Candidates")
        table.add_column("#", style="dim")
        table.add_column("Name")
        table.add_column("Headline")
        table.add_column("Skills")
        table.add_column("Conf")
        table.add_column("Source")
        for i, c in enumerate(corpus.candidates, 1):
            table.add_row(
                str(i),
                c.full_name or "—",
                (c.headline or "—")[:40],
                ", ".join(c.skills[:5]) or "—",
                f"{c.confidence:.2f}",
                c.source_name,
            )
        if corpus.candidates:
            console.print(table)

    if corpus.failed:
        console.print("\n[red]Failed:[/]")
        for f in corpus.failed:
            console.print(f"  • {f.source_path}: {f.error}")

    console.print("\n[bold]Wrote[/]")
    for kind, path in written.items():
        console.print(f"  {kind:14} {path}")
    if corpus.ratings and "llm" in written:
        console.print(
            "\n[dim]Already ranked offline. Optional next step: feed llm_pack.md to an LLM to[/]\n"
            "  [cyan]validate the shortlist, write interview questions, or panel-ready writeups.[/]"
        )
    elif "llm" in written:
        console.print(
            "\n[dim]Tip: pass [cyan]--vacancy announcement.pdf[/] to score candidates now.[/]\n"
            "  Or feed llm_pack.md to an LLM with a ranking prompt."
        )


@app.command("session-serve")
def session_serve(
    store: Optional[Path] = typer.Option(None, "--store"),
    watch: bool = typer.Option(False, "--watch", help="Poll every 2s"),
) -> None:
    """List pending session LLM requests for the Grok agent to fulfill."""
    import time

    settings = merge_settings(store=store)
    home = settings.ensure_home()
    pending_dir = home / "session_llm" / "pending"

    def once() -> int:
        files = sorted(pending_dir.glob("*.json")) if pending_dir.is_dir() else []
        if not files:
            console.print("[dim]No pending session LLM requests.[/]")
            return 0
        for f in files:
            console.print(Panel_file(f))
        return len(files)

    def Panel_file(f: Path) -> str:
        return f"[bold yellow]PENDING[/] {f}\n{f.read_text(encoding='utf-8')[:4000]}\n---\nWrite response to:\n  {home / 'session_llm' / 'done' / f.name}\n  shape: {{\"content\": \"<json string or object>\", \"model\": \"session-grok\"}}"

    if not watch:
        once()
        return
    console.print(f"Watching {pending_dir} (Ctrl+C to stop)")
    try:
        while True:
            once()
            time.sleep(2)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    app()
