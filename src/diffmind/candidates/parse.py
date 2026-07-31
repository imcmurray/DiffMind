from __future__ import annotations

import re
import uuid
from pathlib import Path

from diffmind.candidates.models import (
    CandidateProfile,
    ContactInfo,
    Education,
    WorkExperience,
)
from diffmind.models.extracted import ExtractedDocument
from diffmind.util.hashing import sha256_hex
from diffmind.util.text import collapse_ws

# Section headers commonly found on resumes
_SECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("summary", re.compile(
        r"^(?:professional\s+)?(?:summary|profile|objective|about(?:\s+me)?|"
        r"career\s+summary|executive\s+summary)\s*:?\s*$",
        re.I,
    )),
    ("experience", re.compile(
        r"^(?:work\s+)?(?:experience|employment(?:\s+history)?|professional\s+experience|"
        r"work\s+history|career\s+history)\s*:?\s*$",
        re.I,
    )),
    ("education", re.compile(
        r"^(?:education|academic\s+background|academic\s+history|degrees?)\s*:?\s*$",
        re.I,
    )),
    ("skills", re.compile(
        r"^(?:skills|technical\s+skills|core\s+competencies|competencies|"
        r"technologies|tech\s+stack|expertise|key\s+skills)\s*:?\s*$",
        re.I,
    )),
    ("certifications", re.compile(
        r"^(?:certifications?|licenses?(?:\s+&\s+certifications?)?|"
        r"professional\s+certifications?)\s*:?\s*$",
        re.I,
    )),
    ("languages", re.compile(
        r"^(?:languages?(?:\s+spoken)?)\s*:?\s*$",
        re.I,
    )),
    ("projects", re.compile(
        r"^(?:projects?|selected\s+projects|personal\s+projects)\s*:?\s*$",
        re.I,
    )),
    ("awards", re.compile(
        r"^(?:awards?|honors?(?:\s+&\s+awards?)?|achievements?)\s*:?\s*$",
        re.I,
    )),
]

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[\s\-.]?)?(?:\(?\d{3}\)?[\s\-.]?)\d{3}[\s\-.]?\d{4}(?!\d)"
)
_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>\[\]()\"']+|linkedin\.com/in/[A-Za-z0-9_\-/]+|"
    r"github\.com/[A-Za-z0-9_\-/]+",
    re.I,
)
_DATE_RANGE_RE = re.compile(
    r"(?P<start>(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?|\d{1,2}[/\-])[a-zA-Z0-9/\-.,\s]{0,12}\d{2,4}|Present|Current|"
    r"Now|\d{4})"
    r"\s*[\-–—to]+\s*"
    r"(?P<end>(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?|\d{1,2}[/\-])[a-zA-Z0-9/\-.,\s]{0,12}\d{2,4}|Present|Current|"
    r"Now|\d{4})",
    re.I,
)
_YEAR_RANGE_RE = re.compile(
    r"\b(?P<start>(?:19|20)\d{2})\s*[\-–—to]+\s*(?P<end>(?:19|20)\d{2}|Present|Current|Now)\b",
    re.I,
)
_DEGREE_RE = re.compile(
    r"\b(?:B\.?S\.?|B\.?A\.?|M\.?S\.?|M\.?A\.?|M\.?B\.?A\.?|Ph\.?D\.?|J\.?D\.?|"
    r"Associate(?:'s)?|Bachelor(?:'s)?|Master(?:'s)?|Doctorate|"
    r"Bachelors?|Masters?)\b"
    r"(?:\s+(?:of|in)\s+[A-Za-z][A-Za-z\s&/]{2,40})?",
    re.I,
)
_NAME_LINE_RE = re.compile(
    r"^[A-Z][a-zA-Z'’\-]+(?:\s+[A-Z][a-zA-Z'’\-.]+){0,3}$"
)
_BULLET_RE = re.compile(r"^[\s]*(?:[•●○◦▪▸►\-\*]|\d+[.)])\s+")
_MAX_RAW = 80_000


def _source_format(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext in {".txt", ".md", ".markdown", ".rst"}:
        return "text"
    return "unknown"


def _normalize_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in (text or "").splitlines():
        line = collapse_ws(raw)
        if line:
            lines.append(line)
    return lines


def _match_section(line: str) -> str | None:
    stripped = line.strip().rstrip(":").strip()
    # Single-line headers only (avoid matching prose)
    if len(stripped) > 48 or len(stripped.split()) > 5:
        return None
    for name, pat in _SECTION_PATTERNS:
        if pat.match(stripped):
            return name
    return None


def _split_sections(lines: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    header: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        sec = _match_section(line)
        if sec is not None:
            current = sec
            sections.setdefault(current, [])
            continue
        if current is None:
            header.append(line)
        else:
            sections[current].append(line)
    return header, sections


def _extract_contact(text: str, header_lines: list[str]) -> ContactInfo:
    emails = sorted(set(_EMAIL_RE.findall(text)))
    phones = sorted(set(collapse_ws(p) for p in _PHONE_RE.findall(text)))
    links: list[str] = []
    for m in _URL_RE.findall(text):
        u = m.rstrip(".,);]")
        if not u.lower().startswith("http"):
            u = "https://" + u
        if u not in links:
            links.append(u)

    location = None
    # Look for City, ST patterns in header
    loc_re = re.compile(
        r"\b([A-Z][a-zA-Z .]+,\s*[A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?)\b"
    )
    for line in header_lines[:8]:
        m = loc_re.search(line)
        if m:
            location = m.group(1).strip()
            break

    return ContactInfo(emails=emails, phones=phones, links=links, location=location)


def _guess_name(header_lines: list[str], source_name: str, contact: ContactInfo) -> str | None:
    skip_tokens = {
        "resume", "curriculum", "vitae", "cv", "phone", "email", "mobile",
        "address", "linkedin", "github", "portfolio", "objective", "summary",
    }
    for line in header_lines[:6]:
        if _EMAIL_RE.search(line) or _PHONE_RE.search(line) or _URL_RE.search(line):
            continue
        candidate = line.strip()
        # Strip leading labels
        candidate = re.sub(r"^(?:name|candidate)\s*[:\-]\s*", "", candidate, flags=re.I)
        if any(tok in candidate.casefold() for tok in skip_tokens):
            continue
        if _NAME_LINE_RE.match(candidate) and 2 <= len(candidate.split()) <= 4:
            return candidate
        # Allow ALL CAPS names
        if (
            candidate.isupper()
            and 2 <= len(candidate.split()) <= 4
            and all(p.isalpha() or p in {"-", "'"} for p in candidate.replace(" ", ""))
        ):
            return candidate.title()

    # Fallback: email local-part
    if contact.emails:
        local = contact.emails[0].split("@", 1)[0]
        parts = re.split(r"[._+\-]+", local)
        if 1 < len(parts) <= 3 and all(p.isalpha() and len(p) > 1 for p in parts):
            return " ".join(p.title() for p in parts)

    # Fallback: filename
    stem = Path(source_name).stem
    stem = re.sub(r"(?i)[\-_]?(resume|cv|curriculum.?vitae)$", "", stem)
    stem = re.sub(r"[_\-]+", " ", stem).strip()
    if stem and 1 < len(stem.split()) <= 4:
        return stem.title()
    return None


def _guess_headline(header_lines: list[str], name: str | None) -> str | None:
    for line in header_lines[:8]:
        if name and line.strip().casefold() == name.casefold():
            continue
        if _EMAIL_RE.search(line) or _PHONE_RE.search(line) or _URL_RE.search(line):
            continue
        if _match_section(line):
            continue
        if 3 <= len(line) <= 80 and not line.endswith("."):
            # Prefer lines that look like job titles
            if re.search(
                r"(?i)\b(engineer|developer|manager|director|analyst|architect|"
                r"specialist|consultant|administrator|lead|officer|scientist)\b",
                line,
            ):
                return line
    # Second pass: any short non-contact line under the name
    for line in header_lines[:6]:
        if name and line.strip().casefold() == name.casefold():
            continue
        if _EMAIL_RE.search(line) or _PHONE_RE.search(line):
            continue
        if 8 <= len(line) <= 70:
            return line
    return None


def _parse_skill_lines(lines: list[str]) -> list[str]:
    skills: list[str] = []
    seen: set[str] = set()
    for line in lines:
        # Prefer comma / pipe / bullet splits
        chunks = re.split(r"[,|;/•●]|(?:\s{2,})", line)
        if len(chunks) == 1:
            # "Skills: Python, Java" already stripped of header; still try colon
            if ":" in line and len(line) < 200:
                chunks = re.split(r"[,;|]", line.split(":", 1)[-1])
            else:
                chunks = [_BULLET_RE.sub("", line)]
        for c in chunks:
            s = collapse_ws(c).strip(" ·•-")
            if not s or len(s) > 48:
                continue
            # Reject sentences
            if len(s.split()) > 6:
                continue
            key = s.casefold()
            if key in seen:
                continue
            seen.add(key)
            skills.append(s)
    return skills[:80]


def _is_bullet(line: str) -> bool:
    return bool(_BULLET_RE.match(line))


def _parse_experience(lines: list[str]) -> list[WorkExperience]:
    if not lines:
        return []

    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        # New job often starts with a date range on the line or next to title
        starts_job = bool(_DATE_RANGE_RE.search(line) or _YEAR_RANGE_RE.search(line))
        looks_header = (
            not _is_bullet(line)
            and len(line) < 100
            and not line.endswith(".")
        )
        if current and (starts_job or (looks_header and current and _is_bullet(current[-1]))):
            # Heuristic: blank-less block boundary when previous ended with bullets
            if starts_job and not _is_bullet(line):
                blocks.append(current)
                current = [line]
                continue
        current.append(line)
    if current:
        blocks.append(current)

    # If only one huge block, split on date-range lines
    if len(blocks) == 1 and len(lines) > 6:
        blocks = []
        current = []
        for line in lines:
            if current and not _is_bullet(line) and (
                _DATE_RANGE_RE.search(line) or _YEAR_RANGE_RE.search(line)
            ):
                blocks.append(current)
                current = [line]
            else:
                current.append(line)
        if current:
            blocks.append(current)

    experiences: list[WorkExperience] = []
    for block in blocks[:20]:
        if not block:
            continue
        header = block[0]
        bullets = [_BULLET_RE.sub("", ln).strip() for ln in block[1:] if _is_bullet(ln)]
        # Non-bullet continuation lines after header become bullets if short
        if not bullets:
            bullets = [ln for ln in block[1:] if len(ln) > 20][:12]

        start = end = None
        is_current = False
        m = _DATE_RANGE_RE.search(header) or _YEAR_RANGE_RE.search(header)
        rest = header
        if m:
            start = collapse_ws(m.group("start"))
            end = collapse_ws(m.group("end"))
            is_current = end.casefold() in {"present", "current", "now"}
            rest = collapse_ws(header[: m.start()] + " " + header[m.end() :])

        title = organization = location = None
        # Patterns: "Title — Org" / "Title at Org" / "Org | Title"
        for sep in (" — ", " – ", " - ", " | ", " at ", " @ "):
            if sep in rest:
                left, right = rest.split(sep, 1)
                left, right = left.strip(" ,|"), right.strip(" ,|")
                if sep.strip() in {"at", "@"}:
                    title, organization = left, right
                elif "|" in sep or left and right:
                    # Prefer title-like left if it has role words
                    if re.search(r"(?i)engineer|developer|manager|director|analyst|lead", left):
                        title, organization = left, right
                    elif re.search(r"(?i)engineer|developer|manager|director|analyst|lead", right):
                        organization, title = left, right
                    else:
                        title, organization = left, right
                break
        if title is None:
            # Second line might hold org
            title = rest or None
            if len(block) > 1 and not _is_bullet(block[1]) and len(block[1]) < 80:
                organization = block[1]
                if organization in (title or ""):
                    organization = None

        experiences.append(
            WorkExperience(
                title=title or None,
                organization=organization,
                location=location,
                start=start,
                end=end,
                is_current=is_current,
                bullets=bullets[:15],
                raw="\n".join(block)[:2000],
            )
        )
    return experiences


def _parse_education(lines: list[str]) -> list[Education]:
    if not lines:
        return []
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if current and (
            _DEGREE_RE.search(line)
            or _YEAR_RANGE_RE.search(line)
            or _DATE_RANGE_RE.search(line)
        ) and not _is_bullet(line):
            blocks.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append(current)

    out: list[Education] = []
    for block in blocks[:12]:
        text = " ".join(block)
        degree = None
        m = _DEGREE_RE.search(text)
        if m:
            degree = collapse_ws(m.group(0))
        start = end = None
        dm = _DATE_RANGE_RE.search(text) or _YEAR_RANGE_RE.search(text)
        if dm:
            start = collapse_ws(dm.group("start"))
            end = collapse_ws(dm.group("end"))
        institution = None
        # University / College / Institute / School
        inst_m = re.search(
            r"\b([A-Z][A-Za-z .&'\-]+(?:University|College|Institute|School|Academy)\b"
            r"(?: of [A-Z][A-Za-z .&'\-]+)?)",
            text,
        )
        if inst_m:
            institution = collapse_ws(inst_m.group(1))
        elif block:
            # First non-degree line as institution guess
            for ln in block:
                if not _DEGREE_RE.search(ln) and not _YEAR_RANGE_RE.search(ln):
                    institution = ln
                    break
            if institution is None:
                institution = block[0]
        # Strip dates / degree from institution so export doesn't double them
        if institution:
            cleaned = institution
            if degree:
                cleaned = cleaned.replace(degree, " ")
            cleaned = _DATE_RANGE_RE.sub(" ", cleaned)
            cleaned = _YEAR_RANGE_RE.sub(" ", cleaned)
            cleaned = re.sub(r"\s*[\-–—|]\s*", " — ", cleaned)
            cleaned = collapse_ws(cleaned).strip(" —|")
            institution = cleaned or institution
        out.append(
            Education(
                degree=degree,
                institution=institution,
                start=start,
                end=end,
                details=[_BULLET_RE.sub("", ln) for ln in block if _is_bullet(ln)][:8],
                raw="\n".join(block)[:1500],
            )
        )
    return out


def _list_section_items(lines: list[str]) -> list[str]:
    items: list[str] = []
    for line in lines:
        if _is_bullet(line):
            items.append(_BULLET_RE.sub("", line).strip())
        elif "," in line and len(line) < 200:
            for part in line.split(","):
                p = part.strip()
                if p:
                    items.append(p)
        else:
            items.append(line)
    # de-dupe preserve order
    seen: set[str] = set()
    out: list[str] = []
    for i in items:
        k = i.casefold()
        if k in seen or not i:
            continue
        seen.add(k)
        out.append(i)
    return out[:40]


def parse_resume(
    extracted: ExtractedDocument,
    *,
    candidate_id: str | None = None,
    max_raw_chars: int = _MAX_RAW,
) -> CandidateProfile:
    """Rule-based resume → CandidateProfile (offline, deterministic)."""
    text = extracted.full_text or ""
    lines = _normalize_lines(text)
    header, sections = _split_sections(lines)
    contact = _extract_contact(text, header)
    name = _guess_name(header, extracted.source_name, contact)
    headline = _guess_headline(header, name)

    summary_lines = sections.get("summary") or []
    summary = " ".join(summary_lines) if summary_lines else None
    if summary and len(summary) > 1200:
        summary = summary[:1199].rstrip() + "…"

    skills = _parse_skill_lines(sections.get("skills") or [])
    experience = _parse_experience(sections.get("experience") or [])
    education = _parse_education(sections.get("education") or [])
    certifications = _list_section_items(sections.get("certifications") or [])
    languages = _list_section_items(sections.get("languages") or [])

    # If no skills section, harvest tech tokens from whole text (light)
    if not skills:
        tech_hints = re.findall(
            r"\b(?:Python|Java|JavaScript|TypeScript|Go|Rust|C\+\+|C#|SQL|AWS|Azure|"
            r"GCP|Docker|Kubernetes|React|Node\.?js|Linux|PostgreSQL|MySQL|"
            r"Terraform|Ansible|PyTorch|TensorFlow|FastAPI|Django|Flask|"
            r"Spring|GraphQL|Redis|MongoDB|Kafka)\b",
            text,
        )
        seen: set[str] = set()
        for t in tech_hints:
            k = t.casefold()
            if k not in seen:
                seen.add(k)
                skills.append(t)

    section_texts = {k: "\n".join(v) for k, v in sections.items() if v}
    warnings: list[str] = []
    if not name:
        warnings.append("could_not_detect_name")
    if not experience and "experience" not in sections:
        warnings.append("no_experience_section")
    if not skills:
        warnings.append("no_skills_detected")
    if not contact.emails:
        warnings.append("no_email")

    # Confidence: simple coverage score
    score = 0.25
    if name:
        score += 0.15
    if contact.emails:
        score += 0.1
    if experience:
        score += 0.2
    if education:
        score += 0.1
    if skills:
        score += 0.1
    if summary:
        score += 0.05
    score = min(0.95, score)

    raw = text if len(text) <= max_raw_chars else text[: max_raw_chars - 1] + "…"
    cid = candidate_id or f"cand_{uuid.uuid4().hex[:12]}"

    return CandidateProfile(
        candidate_id=cid,
        source_path=extracted.source_path,
        source_name=extracted.source_name,
        source_format=_source_format(extracted.source_name),  # type: ignore[arg-type]
        full_name=name,
        headline=headline,
        summary=summary,
        contact=contact,
        skills=skills,
        experience=experience,
        education=education,
        certifications=certifications,
        languages=languages,
        section_texts=section_texts,
        raw_text=raw,
        content_hash=sha256_hex(text),
        extraction_mode="rules",
        confidence=round(score, 3),
        warnings=warnings,
        meta={
            "page_count": extracted.page_count,
            "sections_found": sorted(sections.keys()),
        },
    )
