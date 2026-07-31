from __future__ import annotations

import re
from datetime import datetime

from diffmind.candidates.models import CandidateProfile, CandidateRating, ScoreBreakdown
from diffmind.candidates.vacancy import VacancyAnnouncement
from diffmind.util.text import collapse_ws

# Aliases so "K8s" matches "Kubernetes", etc.
_SKILL_ALIASES: dict[str, set[str]] = {
    "k8s": {"kubernetes", "k8s"},
    "kubernetes": {"kubernetes", "k8s"},
    "js": {"javascript", "js"},
    "javascript": {"javascript", "js"},
    "ts": {"typescript", "ts"},
    "typescript": {"typescript", "ts"},
    "node": {"node", "nodejs", "node.js"},
    "nodejs": {"node", "nodejs", "node.js"},
    "node.js": {"node", "nodejs", "node.js"},
    "postgres": {"postgresql", "postgres"},
    "postgresql": {"postgresql", "postgres"},
    "azure ad": {"azure ad", "entra id", "azure active directory"},
    "entra id": {"azure ad", "entra id", "azure active directory"},
    "ci/cd": {"ci/cd", "cicd", "continuous integration"},
    "c++": {"c++", "cpp"},
    "c#": {"c#", "csharp", "c sharp"},
    ".net": {".net", "dotnet", "asp.net"},
    "ml": {"machine learning", "ml"},
    "machine learning": {"machine learning", "ml"},
}


def _norm(s: str) -> str:
    return collapse_ws(s or "").casefold()


def _skill_keys(skill: str) -> set[str]:
    n = _norm(skill)
    keys = {n, n.replace(".", ""), n.replace(" ", "")}
    if n in _SKILL_ALIASES:
        keys |= _SKILL_ALIASES[n]
    return keys


def _candidate_skill_universe(c: CandidateProfile) -> set[str]:
    """All skill-like tokens from structured fields + raw text (light)."""
    keys: set[str] = set()
    for s in c.skills:
        keys |= _skill_keys(s)
    for cert in c.certifications:
        keys |= _skill_keys(cert)
        for part in re.split(r"[,;/|]", cert):
            if part.strip():
                keys |= _skill_keys(part.strip())
    # Headline + recent titles
    if c.headline:
        keys |= _skill_keys(c.headline)
        for w in re.findall(r"[A-Za-z][A-Za-z+#.\-]{1,20}", c.headline):
            keys |= _skill_keys(w)
    for exp in c.experience[:6]:
        if exp.title:
            for w in re.findall(r"[A-Za-z][A-Za-z+#.\-]{1,20}", exp.title):
                keys |= _skill_keys(w)
        for b in exp.bullets[:5]:
            for w in re.findall(
                r"\b(?:Python|Java|JavaScript|TypeScript|Go|Rust|AWS|Azure|GCP|"
                r"Docker|Kubernetes|K8s|Linux|PostgreSQL|React|Terraform|"
                r"FastAPI|Django|Redis|Kafka|SQL)\b",
                b,
                re.I,
            ):
                keys |= _skill_keys(w)
    # Raw text fallback for skills listed only in prose
    if c.raw_text:
        for w in re.findall(
            r"\b(?:Python|Java|JavaScript|TypeScript|Go|Rust|C\+\+|C#|SQL|AWS|Azure|"
            r"GCP|Docker|Kubernetes|Linux|PostgreSQL|MySQL|MongoDB|Redis|Kafka|"
            r"Terraform|Ansible|React|Node\.?js|FastAPI|Django|Flask|Spring|"
            r"GraphQL|PowerShell|VMware|Active Directory|NIST|FedRAMP)\b",
            c.raw_text,
            re.I,
        ):
            keys |= _skill_keys(w)
    return keys


def _match_skills(
    required: list[str],
    cand_keys: set[str],
) -> tuple[list[str], list[str]]:
    matched: list[str] = []
    missing: list[str] = []
    for skill in required:
        sk = _skill_keys(skill)
        if sk & cand_keys:
            matched.append(skill)
        else:
            missing.append(skill)
    return matched, missing


def _estimate_years(c: CandidateProfile) -> float | None:
    """Rough total years from experience date ranges (best-effort)."""
    year_re = re.compile(r"\b((?:19|20)\d{2})\b")
    spans: list[tuple[int, int]] = []
    now_y = datetime.now().year
    for exp in c.experience:
        start_y = end_y = None
        if exp.start:
            ys = year_re.findall(exp.start)
            if ys:
                start_y = int(ys[0])
        if exp.end:
            if re.search(r"(?i)present|current|now", exp.end):
                end_y = now_y
            else:
                ye = year_re.findall(exp.end)
                if ye:
                    end_y = int(ye[0])
        elif exp.is_current:
            end_y = now_y
        if start_y and end_y and end_y >= start_y:
            spans.append((start_y, end_y))
        elif start_y and not end_y:
            spans.append((start_y, now_y))

    if not spans:
        # "8 years" in summary
        m = re.search(
            r"\b(\d+)\+?\s*(?:years?|yrs?)\b",
            " ".join(filter(None, [c.summary or "", c.headline or ""])),
            re.I,
        )
        if m:
            return float(min(40, int(m.group(1))))
        return None

    # Merge overlapping year spans
    spans.sort()
    merged: list[list[int]] = []
    for a, b in spans:
        if not merged or a > merged[-1][1]:
            merged.append([a, b])
        else:
            merged[-1][1] = max(merged[-1][1], b)
    total = sum(b - a for a, b in merged)
    return float(max(0, min(40, total)))


def _title_score(c: CandidateProfile, vacancy: VacancyAnnouncement) -> tuple[float, list[str]]:
    """0..1 role/title alignment."""
    reasons: list[str] = []
    hay = " ".join(
        filter(
            None,
            [
                c.headline or "",
                c.summary or "",
                " ".join(e.title or "" for e in c.experience[:4]),
            ],
        )
    ).casefold()
    if not hay:
        return 0.0, ["no title/headline to match"]

    score = 0.0
    targets = [vacancy.title or ""] + list(vacancy.keywords)
    targets = [t for t in targets if t and len(t) > 2]
    if not targets:
        return 0.5, ["vacancy has no title/keywords — neutral title score"]

    hits = 0
    for t in targets:
        # Token overlap for multi-word titles
        tokens = [w for w in re.findall(r"[a-z0-9+#]+", t.casefold()) if len(w) > 2]
        stop = {"and", "the", "for", "with", "senior", "junior", "level"}
        tokens = [w for w in tokens if w not in stop]
        if not tokens:
            continue
        matched = sum(1 for w in tokens if w in hay)
        if matched:
            hits += 1
            ratio = matched / len(tokens)
            score = max(score, ratio)
            if ratio >= 0.5:
                reasons.append(f"title/keyword overlap: «{t}»")
    if hits == 0:
        reasons.append("little title/role keyword overlap")
        return 0.15, reasons
    return min(1.0, score), reasons


def _education_score(c: CandidateProfile, vacancy: VacancyAnnouncement) -> tuple[float, list[str]]:
    if not vacancy.education_requirements:
        return 0.7, ["no education requirement stated — neutral"]

    cand_edu = " ".join(
        filter(
            None,
            [
                " ".join(filter(None, [e.degree, e.field, e.institution, e.raw]))
                for e in c.education
            ],
        )
    ).casefold()
    if not cand_edu:
        cand_edu = (c.raw_text or "").casefold()

    level_order = [
        ("high school", 1),
        ("ged", 1),
        ("associate", 2),
        ("bachelor", 3),
        ("b.s", 3),
        ("b.a", 3),
        ("master", 4),
        ("m.s", 4),
        ("m.a", 4),
        ("m.b.a", 4),
        ("mba", 4),
        ("ph.d", 5),
        ("phd", 5),
        ("doctorate", 5),
        ("j.d", 5),
    ]

    def level(text: str) -> int:
        best = 0
        for needle, lv in level_order:
            if needle in text:
                best = max(best, lv)
        return best

    req_level = max((level(r.casefold()) for r in vacancy.education_requirements), default=0)
    cand_level = level(cand_edu)
    reasons: list[str] = []
    if req_level == 0:
        # Field-specific without level — substring check
        hits = [r for r in vacancy.education_requirements if r.casefold()[:12] in cand_edu or any(
            tok in cand_edu for tok in r.casefold().split() if len(tok) > 4
        )]
        if hits:
            return 0.85, [f"education mentions match: {hits[0][:60]}"]
        return 0.4, ["education requirement present but hard to verify"]

    if cand_level >= req_level:
        reasons.append(f"education level meets requirement (cand={cand_level}, req={req_level})")
        return 1.0, reasons
    if cand_level == 0:
        return 0.25, ["could not determine candidate education level"]
    reasons.append(f"education level below requirement (cand={cand_level}, req={req_level})")
    return max(0.2, cand_level / req_level * 0.7), reasons


def _years_score(
    estimated: float | None,
    required: int | None,
) -> tuple[float, list[str]]:
    if required is None:
        if estimated is None:
            return 0.6, ["no years requirement; experience years unknown"]
        return 0.75, [f"~{estimated:.0f}y experience (no years bar on vacancy)"]
    if estimated is None:
        return 0.35, [f"vacancy wants {required}+ years; could not estimate from resume"]
    if estimated >= required:
        return 1.0, [f"~{estimated:.0f}y experience meets {required}+ year requirement"]
    # Partial credit
    ratio = estimated / required
    return max(0.15, min(0.9, ratio)), [
        f"~{estimated:.0f}y experience vs {required}+ required"
    ]


def rate_candidate(
    candidate: CandidateProfile,
    vacancy: VacancyAnnouncement,
) -> CandidateRating:
    """Offline heuristic rating of one candidate against a vacancy."""
    cand_keys = _candidate_skill_universe(candidate)
    req_matched, req_missing = _match_skills(vacancy.required_skills, cand_keys)
    pref_matched, pref_missing = _match_skills(vacancy.preferred_skills, cand_keys)

    if vacancy.required_skills:
        skill_score = len(req_matched) / len(vacancy.required_skills)
    else:
        # Fall back to preferred + keyword skills
        pool = vacancy.preferred_skills or []
        if pool:
            skill_score = len(pref_matched) / len(pool)
        else:
            skill_score = 0.5

    # Preferred skills as soft boost already separate; slight lift if many preferred
    if vacancy.preferred_skills and pref_matched:
        skill_score = min(1.0, skill_score + 0.05 * (len(pref_matched) / max(1, len(vacancy.preferred_skills))))

    years_est = _estimate_years(candidate)
    years_score, years_reasons = _years_score(years_est, vacancy.required_years)
    title_score, title_reasons = _title_score(candidate, vacancy)
    edu_score, edu_reasons = _education_score(candidate, vacancy)

    # Weights: skills dominate, then years, title, education
    weights = {
        "skills": 0.45,
        "years": 0.20,
        "title": 0.20,
        "education": 0.15,
    }
    overall = (
        weights["skills"] * skill_score
        + weights["years"] * years_score
        + weights["title"] * title_score
        + weights["education"] * edu_score
    )
    # Penalize empty/low-confidence parses slightly
    if candidate.confidence < 0.45:
        overall *= 0.9

    overall_pct = round(100.0 * overall, 1)

    strengths: list[str] = []
    gaps: list[str] = []
    if req_matched:
        strengths.append(f"required skills: {', '.join(req_matched[:8])}")
    if pref_matched:
        strengths.append(f"preferred skills: {', '.join(pref_matched[:6])}")
    strengths.extend(title_reasons[:2])
    strengths.extend([r for r in years_reasons if "meets" in r or "no years bar" in r][:1])
    strengths.extend([r for r in edu_reasons if "meets" in r or "match" in r][:1])

    if req_missing:
        gaps.append(f"missing required skills: {', '.join(req_missing[:8])}")
    if pref_missing and vacancy.preferred_skills:
        gaps.append(f"missing preferred: {', '.join(pref_missing[:5])}")
    gaps.extend([r for r in years_reasons if "vs" in r or "could not" in r][:1])
    gaps.extend([r for r in edu_reasons if "below" in r or "could not" in r][:1])
    gaps.extend([r for r in title_reasons if "little" in r or "no title" in r][:1])

    # Band
    if overall_pct >= 80:
        band = "strong"
    elif overall_pct >= 60:
        band = "good"
    elif overall_pct >= 40:
        band = "partial"
    else:
        band = "weak"

    rationale_bits = [
        f"{band.upper()} match ({overall_pct:.0f}/100).",
        f"Skills {skill_score:.0%} ({len(req_matched)}/{len(vacancy.required_skills) or '—'} required).",
    ]
    if vacancy.required_years is not None:
        y = f"~{years_est:.0f}y" if years_est is not None else "unknown years"
        rationale_bits.append(f"Experience {y} vs {vacancy.required_years}+ required.")
    if req_missing:
        rationale_bits.append(f"Gaps: {', '.join(req_missing[:5])}.")
    if req_matched and not req_missing:
        rationale_bits.append("All mined required skills present.")

    return CandidateRating(
        candidate_id=candidate.candidate_id,
        full_name=candidate.full_name,
        source_name=candidate.source_name,
        overall_score=overall_pct,
        band=band,  # type: ignore[arg-type]
        rank=0,  # filled by rate_corpus
        breakdown=ScoreBreakdown(
            skills=round(skill_score * 100, 1),
            years=round(years_score * 100, 1),
            title=round(title_score * 100, 1),
            education=round(edu_score * 100, 1),
        ),
        required_skills_matched=req_matched,
        required_skills_missing=req_missing,
        preferred_skills_matched=pref_matched,
        preferred_skills_missing=pref_missing,
        estimated_years=years_est,
        required_years=vacancy.required_years,
        strengths=strengths[:8],
        gaps=gaps[:8],
        rationale=" ".join(rationale_bits),
        method="rules",
    )


def rate_corpus(
    candidates: list[CandidateProfile],
    vacancy: VacancyAnnouncement,
) -> list[CandidateRating]:
    ratings = [rate_candidate(c, vacancy) for c in candidates]
    ratings.sort(
        key=lambda r: (-r.overall_score, (r.full_name or "").casefold(), r.candidate_id)
    )
    for i, r in enumerate(ratings, 1):
        r.rank = i
    return ratings
