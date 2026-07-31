from __future__ import annotations

import json
import re
from pathlib import Path

from diffmind.candidates.models import CandidateCorpus, CandidateProfile, CandidateRating


def _cand_heading(c: CandidateProfile) -> str:
    name = c.full_name or Path(c.source_name).stem
    return f"{name} ({c.candidate_id})"


def candidate_to_llm_block(c: CandidateProfile, *, include_raw: bool = False) -> str:
    """Compact, token-efficient block for one candidate."""
    lines: list[str] = []
    name = c.full_name or "(unknown name)"
    lines.append(f"### {name}")
    lines.append(f"- id: `{c.candidate_id}`")
    lines.append(f"- source: `{c.source_name}` ({c.source_format})")
    if c.headline:
        lines.append(f"- headline: {c.headline}")
    if c.contact.emails or c.contact.phones or c.contact.location:
        bits = []
        if c.contact.emails:
            bits.append(", ".join(c.contact.emails))
        if c.contact.phones:
            bits.append(", ".join(c.contact.phones))
        if c.contact.location:
            bits.append(c.contact.location)
        lines.append(f"- contact: {'; '.join(bits)}")
    if c.contact.links:
        lines.append(f"- links: {', '.join(c.contact.links[:5])}")
    if c.summary:
        lines.append(f"- summary: {c.summary}")
    if c.skills:
        lines.append(f"- skills: {', '.join(c.skills[:40])}")
    if c.experience:
        lines.append("- experience:")
        for exp in c.experience[:8]:
            when = ""
            if exp.start or exp.end:
                when = f" ({exp.start or '?'} – {exp.end or '?'})"
            title = exp.title or "?"
            org = f" @ {exp.organization}" if exp.organization else ""
            lines.append(f"  - {title}{org}{when}")
            for b in exp.bullets[:4]:
                lines.append(f"    - {b}")
    if c.education:
        lines.append("- education:")
        for ed in c.education[:5]:
            deg = (ed.degree or "").strip(" —")
            inst = (ed.institution or "").strip(" —")
            if deg and inst and deg.casefold() in inst.casefold():
                label = inst
            elif deg and inst:
                label = f"{deg} — {inst}"
            else:
                label = deg or inst or "?"
            when = ""
            if ed.start or ed.end:
                when = f" ({ed.start or '?'} – {ed.end or '?'})"
            lines.append(f"  - {label}{when}")
    if c.certifications:
        lines.append(f"- certifications: {', '.join(c.certifications[:15])}")
    if c.languages:
        lines.append(f"- languages: {', '.join(c.languages[:10])}")
    if c.warnings:
        lines.append(f"- parse_warnings: {', '.join(c.warnings)}")
    if include_raw and c.raw_text:
        snippet = c.raw_text[:2500]
        if len(c.raw_text) > 2500:
            snippet += "…"
        lines.append("- raw_excerpt:")
        lines.append("```")
        lines.append(snippet)
        lines.append("```")
    return "\n".join(lines)


def vacancy_to_llm_block(vacancy: object) -> str:
    """Compact vacancy summary for the LLM pack."""
    v = vacancy  # VacancyAnnouncement-like
    lines = ["## Vacancy announcement", ""]
    title = getattr(v, "title", None) or "(title not detected)"
    lines.append(f"- **title:** {title}")
    if getattr(v, "series_grade", None):
        lines.append(f"- series/grade: {v.series_grade}")
    if getattr(v, "announcement_number", None):
        lines.append(f"- announcement #: {v.announcement_number}")
    if getattr(v, "location", None):
        lines.append(f"- location: {v.location}")
    if getattr(v, "source_name", None):
        lines.append(f"- source: `{v.source_name}`")
    if getattr(v, "required_years", None) is not None:
        lines.append(f"- required years: {v.required_years}+")
    if getattr(v, "required_skills", None):
        lines.append(f"- required skills (mined): {', '.join(v.required_skills[:25])}")
    if getattr(v, "preferred_skills", None):
        lines.append(f"- preferred skills (mined): {', '.join(v.preferred_skills[:20])}")
    if getattr(v, "education_requirements", None):
        lines.append(f"- education: {', '.join(v.education_requirements[:8])}")
    if getattr(v, "keywords", None):
        lines.append(f"- role keywords: {', '.join(v.keywords[:12])}")
    if getattr(v, "summary", None):
        lines.append(f"- summary: {v.summary}")
    if getattr(v, "duties", None):
        lines.append("- duties:")
        for d in v.duties[:10]:
            lines.append(f"  - {d}")
    raw = getattr(v, "raw_text", "") or ""
    if raw and len(raw) < 4000:
        lines.append("")
        lines.append("<details><summary>Full vacancy text</summary>")
        lines.append("")
        lines.append(raw)
        lines.append("")
        lines.append("</details>")
    elif raw:
        lines.append("")
        lines.append(f"- vacancy_text_excerpt: {raw[:2500]}…")
    lines.append("")
    return "\n".join(lines)


def rating_to_block(r: CandidateRating) -> str:
    lines = [
        f"### #{r.rank} {r.full_name or r.candidate_id} — **{r.overall_score:.0f}/100** ({r.band})",
        f"- id: `{r.candidate_id}` · source: `{r.source_name}`",
        f"- breakdown: skills={r.breakdown.skills:.0f} years={r.breakdown.years:.0f} "
        f"title={r.breakdown.title:.0f} education={r.breakdown.education:.0f}",
        f"- rationale: {r.rationale}",
    ]
    if r.required_skills_matched:
        lines.append(f"- matched required: {', '.join(r.required_skills_matched)}")
    if r.required_skills_missing:
        lines.append(f"- missing required: {', '.join(r.required_skills_missing)}")
    if r.preferred_skills_matched:
        lines.append(f"- matched preferred: {', '.join(r.preferred_skills_matched[:8])}")
    if r.strengths:
        lines.append(f"- strengths: {'; '.join(r.strengths[:5])}")
    if r.gaps:
        lines.append(f"- gaps: {'; '.join(r.gaps[:5])}")
    if r.estimated_years is not None:
        lines.append(f"- estimated experience: ~{r.estimated_years:.0f} years")
    return "\n".join(lines)


def rankings_to_markdown(corpus: CandidateCorpus) -> str:
    """Human-readable ranked shortlist."""
    lines = [
        f"# Rankings — `{corpus.corpus_id}`",
        "",
        f"Generated: {corpus.generated_at.isoformat()}  ",
        f"Method: offline rules (skills 45% · years 20% · title 20% · education 15%)",
        "",
    ]
    vac = corpus.vacancy
    if vac is not None:
        title = getattr(vac, "title", None) or "(untitled vacancy)"
        lines.append(f"**Vacancy:** {title}")
        if getattr(vac, "required_years", None) is not None:
            lines.append(f"**Required years:** {vac.required_years}+")
        if getattr(vac, "required_skills", None):
            lines.append(f"**Required skills:** {', '.join(vac.required_skills[:20])}")
        lines.append("")

    if not corpus.ratings:
        lines.append("_No ratings — provide a vacancy announcement to score candidates._")
        lines.append("")
        return "\n".join(lines)

    lines.extend(
        [
            "| Rank | Score | Band | Name | Matched skills | Missing skills | Source |",
            "|-----:|------:|------|------|----------------|----------------|--------|",
        ]
    )
    for r in corpus.ratings:
        name = (r.full_name or "—").replace("|", "/")
        matched = ", ".join(r.required_skills_matched[:5]).replace("|", "/") or "—"
        missing = ", ".join(r.required_skills_missing[:5]).replace("|", "/") or "—"
        lines.append(
            f"| {r.rank} | {r.overall_score:.0f} | {r.band} | {name} | {matched} | "
            f"{missing} | `{r.source_name}` |"
        )
    lines.append("")
    lines.append("## Detail")
    lines.append("")
    for r in corpus.ratings:
        lines.append(rating_to_block(r))
        lines.append("")
    return "\n".join(lines)


def corpus_to_llm_pack(
    corpus: CandidateCorpus,
    *,
    include_raw: bool = False,
    job_context: str | None = None,
) -> str:
    """
    Produce a single Markdown document optimized for LLM consumption.

    When ratings exist, candidates are ordered by rank and a shortlist section
    leads the pack so an agent can refine (not start from zero).
    """
    parts: list[str] = [
        "# Candidate Corpus (LLM pack)",
        "",
        f"- corpus_id: `{corpus.corpus_id}`",
        f"- generated_at: {corpus.generated_at.isoformat()}",
        f"- candidates: {corpus.candidate_count}",
        f"- failed: {corpus.failed_count}",
        f"- schema_version: {corpus.schema_version}",
        f"- rated: {'yes' if corpus.ratings else 'no'}",
        "",
    ]

    if corpus.ratings:
        parts.extend(
            [
                "## How to use this pack",
                "",
                "Candidates are already **pre-scored offline** against the vacancy",
                "(skills / years / title / education). Use this pack to:",
                "- validate or override the shortlist with deeper judgment",
                "- write interview questions for the top band",
                "- explain gaps in plain language for a hiring panel",
                "",
            ]
        )
    else:
        parts.extend(
            [
                "## How to use this pack",
                "",
                "Each candidate below is normalized from a resume (PDF/DOCX/text).",
                "Fields may be incomplete when the source was unstructured; check `parse_warnings`.",
                "You can: rank against a job description, shortlist, extract skill matrix,",
                "flag missing requirements, or draft interview questions.",
                "",
            ]
        )

    if corpus.vacancy is not None:
        parts.append(vacancy_to_llm_block(corpus.vacancy))
    elif job_context:
        parts.extend(["## Job / role context", "", job_context.strip(), ""])

    if corpus.ratings:
        parts.append("## Offline rankings (start here)")
        parts.append("")
        for r in corpus.ratings:
            parts.append(rating_to_block(r))
            parts.append("")

    # Order candidates by rating rank when available
    by_id = {c.candidate_id: c for c in corpus.candidates}
    ordered: list[CandidateProfile] = []
    if corpus.ratings:
        for r in corpus.ratings:
            if r.candidate_id in by_id:
                ordered.append(by_id[r.candidate_id])
        for c in corpus.candidates:
            if c not in ordered:
                ordered.append(c)
    else:
        ordered = list(corpus.candidates)

    parts.append("## Candidates")
    parts.append("")
    for i, c in enumerate(ordered, 1):
        rating = next((r for r in corpus.ratings if r.candidate_id == c.candidate_id), None)
        head = f"## {i}. {_cand_heading(c)}"
        if rating:
            head += f" — **{rating.overall_score:.0f}/100** ({rating.band})"
        parts.append(head)
        parts.append("")
        if rating:
            parts.append(f"> {rating.rationale}")
            parts.append("")
        parts.append(candidate_to_llm_block(c, include_raw=include_raw))
        parts.append("")

    if corpus.failed:
        parts.append("## Failed sources")
        parts.append("")
        for f in corpus.failed:
            parts.append(f"- `{f.source_path}`: {f.error}")
        parts.append("")

    parts.append("## Compact index (for tools)")
    parts.append("")
    parts.append("```json")
    index = []
    for c in ordered:
        rating = next((r for r in corpus.ratings if r.candidate_id == c.candidate_id), None)
        row = {
            "candidate_id": c.candidate_id,
            "full_name": c.full_name,
            "headline": c.headline,
            "skills": c.skills[:25],
            "emails": c.contact.emails,
            "source_name": c.source_name,
            "confidence": c.confidence,
        }
        if rating:
            row["rank"] = rating.rank
            row["score"] = rating.overall_score
            row["band"] = rating.band
            row["missing_required"] = rating.required_skills_missing
            row["matched_required"] = rating.required_skills_matched
        index.append(row)
    parts.append(json.dumps(index, indent=2))
    parts.append("```")
    parts.append("")
    return "\n".join(parts)


def corpus_to_markdown_table(corpus: CandidateCorpus) -> str:
    """Human-readable overview table + per-candidate sections."""
    lines = [
        f"# Candidate corpus `{corpus.corpus_id}`",
        "",
        f"Generated: {corpus.generated_at.isoformat()}  ",
        f"Candidates: **{corpus.candidate_count}** · Failed: **{corpus.failed_count}**",
        "",
    ]
    if corpus.ratings:
        lines.extend(
            [
                "| Rank | Score | Band | Name | Headline | Skills (top) | Missing | Source |",
                "|-----:|------:|------|------|----------|--------------|---------|--------|",
            ]
        )
        by_id = {c.candidate_id: c for c in corpus.candidates}
        for r in corpus.ratings:
            c = by_id.get(r.candidate_id)
            name = (r.full_name or "—").replace("|", "/")
            head = ((c.headline if c else None) or "—").replace("|", "/")[:40]
            skills = ", ".join((c.skills[:6] if c else [])).replace("|", "/")
            missing = ", ".join(r.required_skills_missing[:4]).replace("|", "/") or "—"
            lines.append(
                f"| {r.rank} | {r.overall_score:.0f} | {r.band} | {name} | {head} | "
                f"{skills} | {missing} | `{r.source_name}` |"
            )
    else:
        lines.extend(
            [
                "| # | Name | Headline | Skills (top) | Email | Confidence | Source |",
                "|---|------|----------|--------------|-------|------------|--------|",
            ]
        )
        for i, c in enumerate(corpus.candidates, 1):
            name = (c.full_name or "—").replace("|", "/")
            head = (c.headline or "—").replace("|", "/")[:40]
            skills = ", ".join(c.skills[:6]).replace("|", "/")
            email = c.contact.emails[0] if c.contact.emails else "—"
            lines.append(
                f"| {i} | {name} | {head} | {skills} | {email} | {c.confidence:.2f} | "
                f"`{c.source_name}` |"
            )
    lines.append("")
    for c in corpus.candidates:
        lines.append(f"## {_cand_heading(c)}")
        lines.append("")
        lines.append(candidate_to_llm_block(c, include_raw=False))
        lines.append("")
    return "\n".join(lines)


def write_corpus_outputs(
    corpus: CandidateCorpus,
    out_dir: Path,
    *,
    include_raw_in_llm_pack: bool = False,
    job_context: str | None = None,
    formats: set[str] | None = None,
) -> dict[str, Path]:
    """
    Write corpus artifacts under out_dir.

    formats: subset of {"json", "md", "llm", "rankings"} — default all available.
    """
    formats = formats or {"json", "md", "llm", "rankings"}
    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    if "json" in formats:
        p = out_dir / "corpus.json"
        p.write_text(corpus.model_dump_json(indent=2), encoding="utf-8")
        written["json"] = p

    if "md" in formats:
        p = out_dir / "candidates.md"
        p.write_text(corpus_to_markdown_table(corpus), encoding="utf-8")
        written["md"] = p

    if "llm" in formats:
        p = out_dir / "llm_pack.md"
        p.write_text(
            corpus_to_llm_pack(
                corpus,
                include_raw=include_raw_in_llm_pack,
                job_context=job_context,
            ),
            encoding="utf-8",
        )
        written["llm"] = p

    if "rankings" in formats and corpus.ratings:
        p = out_dir / "rankings.md"
        p.write_text(rankings_to_markdown(corpus), encoding="utf-8")
        written["rankings"] = p
        p2 = out_dir / "rankings.json"
        p2.write_text(
            json.dumps(
                {
                    "corpus_id": corpus.corpus_id,
                    "vacancy_title": getattr(corpus.vacancy, "title", None)
                    if corpus.vacancy
                    else None,
                    "ratings": [r.model_dump() for r in corpus.ratings],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        written["rankings_json"] = p2

    cand_dir = out_dir / "by_candidate"
    cand_dir.mkdir(exist_ok=True)
    rating_by_id = {r.candidate_id: r for r in corpus.ratings}
    for c in corpus.candidates:
        safe = re_safe(c.candidate_id)
        payload = c.model_dump()
        if c.candidate_id in rating_by_id:
            payload["rating"] = rating_by_id[c.candidate_id].model_dump()
        (cand_dir / f"{safe}.json").write_text(
            json.dumps(payload, indent=2, default=str),
            encoding="utf-8",
        )
    written["by_candidate"] = cand_dir
    return written


def re_safe(s: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", s)[:80]
