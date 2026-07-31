from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from diffmind.candidates.export import write_corpus_outputs
from diffmind.candidates.models import CandidateCorpus, CandidateProfile, FailedCandidate
from diffmind.candidates.parse import parse_resume
from diffmind.candidates.rate import rate_corpus
from diffmind.candidates.vacancy import VacancyAnnouncement, load_vacancy, parse_vacancy_text
from diffmind.sources.base import SourceError
from diffmind.sources.router import discover_files, load_document


def build_candidate_corpus(
    paths: list[str | Path],
    *,
    recursive: bool = True,
    max_pages: int = 100,
    max_file_mb: float = 50.0,
    max_raw_chars: int = 80_000,
    corpus_id: str | None = None,
    vacancy: VacancyAnnouncement | None = None,
    vacancy_path: str | Path | None = None,
    vacancy_text: str | None = None,
) -> CandidateCorpus:
    """Load many resume-like files and normalize into a CandidateCorpus.

    When a vacancy is provided (path, text, or model), candidates are scored
    and sorted by match rank.
    """
    files = discover_files(paths, recursive=recursive)
    # Don't treat the vacancy file itself as a resume if it lives in the same tree
    exclude: set[Path] = set()
    if vacancy_path is not None:
        exclude.add(Path(vacancy_path).expanduser().resolve())
    files = [f for f in files if f.resolve() not in exclude]

    candidates: list[CandidateProfile] = []
    failed: list[FailedCandidate] = []
    source_paths = [str(f) for f in files]

    for f in files:
        try:
            extracted = load_document(f, max_pages=max_pages, max_file_mb=max_file_mb)
            profile = parse_resume(extracted, max_raw_chars=max_raw_chars)
            candidates.append(profile)
        except SourceError as e:
            failed.append(FailedCandidate(source_path=str(f), error=str(e)))
        except Exception as e:
            failed.append(
                FailedCandidate(source_path=str(f), error=f"{type(e).__name__}: {e}")
            )

    # Resolve vacancy
    vac = vacancy
    if vac is None and vacancy_path is not None:
        vac = load_vacancy(vacancy_path, max_pages=max_pages)
    if vac is None and vacancy_text:
        vac = parse_vacancy_text(vacancy_text, source_name="inline")

    ratings = []
    if vac is not None and candidates:
        ratings = rate_corpus(candidates, vac)
        # Reorder candidates to match ranking
        by_id = {c.candidate_id: c for c in candidates}
        ordered = [by_id[r.candidate_id] for r in ratings if r.candidate_id in by_id]
        for c in candidates:
            if c not in ordered:
                ordered.append(c)
        candidates = ordered
    else:
        candidates.sort(
            key=lambda c: (
                (c.full_name or "").casefold(),
                c.source_name.casefold(),
            )
        )

    notes: list[str] = []
    if not files:
        notes.append("No supported files found (.pdf, .docx, .txt, .md).")
    if failed:
        notes.append(f"{len(failed)} file(s) failed extraction.")
    low_conf = sum(1 for c in candidates if c.confidence < 0.5)
    if low_conf:
        notes.append(
            f"{low_conf} candidate(s) have confidence < 0.5 — review parse_warnings."
        )
    if vac is not None:
        notes.append(
            f"Rated against vacancy: {vac.title or vac.source_name or 'untitled'} "
            f"({len(ratings)} scores)."
        )
        if vac.parse_notes:
            notes.append("Vacancy parse notes: " + ", ".join(vac.parse_notes))

    return CandidateCorpus(
        corpus_id=corpus_id or f"corpus_{uuid.uuid4().hex[:12]}",
        generated_at=datetime.now(timezone.utc),
        source_paths=source_paths,
        candidates=candidates,
        failed=failed,
        notes=notes,
        vacancy=vac,
        ratings=ratings,
    )


def build_and_export(
    paths: list[str | Path],
    out_dir: Path,
    *,
    recursive: bool = True,
    max_pages: int = 100,
    max_file_mb: float = 50.0,
    include_raw_in_llm_pack: bool = False,
    job_context: str | None = None,
    vacancy_path: str | Path | None = None,
    vacancy_text: str | None = None,
    formats: set[str] | None = None,
) -> tuple[CandidateCorpus, dict[str, Path]]:
    # Prefer structured vacancy rating; fall back to raw job_context for LLM pack only
    vac_text = vacancy_text
    vac_path = vacancy_path
    if vac_path is None and vac_text is None and job_context:
        vac_text = job_context

    corpus = build_candidate_corpus(
        paths,
        recursive=recursive,
        max_pages=max_pages,
        max_file_mb=max_file_mb,
        vacancy_path=vac_path,
        vacancy_text=vac_text,
    )
    written = write_corpus_outputs(
        corpus,
        out_dir,
        include_raw_in_llm_pack=include_raw_in_llm_pack,
        job_context=job_context if corpus.vacancy is None else None,
        formats=formats,
    )
    return corpus, written
