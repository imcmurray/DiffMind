from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from diffmind.sources.base import load_document
from diffmind.util.text import collapse_ws

# Common tech / role tokens to mine from free text when no explicit skills list
_SKILL_LEXICON = [
    "Python", "Java", "JavaScript", "TypeScript", "Go", "Rust", "C++", "C#", "SQL",
    "AWS", "Azure", "GCP", "Docker", "Kubernetes", "K8s", "Linux", "Windows",
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Kafka", "Terraform", "Ansible",
    "React", "Node.js", "Node", "FastAPI", "Django", "Flask", "Spring", "GraphQL",
    ".NET", "PowerShell", "Bash", "Git", "CI/CD", "Jenkins", "GitHub Actions",
    "Prometheus", "Grafana", "ELK", "Splunk", "Active Directory", "SharePoint",
    "Salesforce", "ServiceNow", "Oracle", "SAP", "Tableau", "Power BI",
    "Machine Learning", "PyTorch", "TensorFlow", "NLP", "REST", "API",
    "Network", "Security", "Cybersecurity", "NIST", "FedRAMP", "FISMA",
    "Project Management", "Agile", "Scrum", "ITIL", "Help Desk", "VMware",
    "Citrix", "Exchange", "Office 365", "Microsoft 365", "Entra ID", "Azure AD",
    "Perl", "Ruby", "PHP", "Swift", "Kotlin", "R", "SAS", "SPSS",
    "OpenShift", "Helm", "Istio", "S3", "EC2", "Lambda", "CloudFormation",
    "Jira", "Confluence", "Figma", "Accessibility", "Section 508",
]

_SECTION_RE = re.compile(
    r"^(?:"
    r"duties|responsibilities|major\s+duties|"
    r"requirements?|qualifications?|minimum\s+qualifications?|"
    r"specialized\s+experience|required\s+experience|"
    r"preferred\s+qualifications?|desired\s+qualifications?|"
    r"education|educational\s+requirements?|"
    r"knowledge,?\s+skills,?\s+and\s+abilities|ksas?|"
    r"how\s+you\s+will\s+be\s+evaluated|evaluation\s+criteria|"
    r"conditions\s+of\s+employment|required\s+documents|"
    r"summary|overview|about\s+the\s+(?:role|position|job)|"
    r"job\s+summary|position\s+summary|who\s+may\s+apply|"
    r"series\s+and\s+grade|salary|benefits|how\s+to\s+apply"
    r")\s*:?\s*$",
    re.I,
)

# "5+ years of professional software engineering experience"
_REQ_YEARS_RE = re.compile(
    r"(?P<n>\d+)\s*\+?\s*(?:years?|yrs?)\s+"
    r"(?:of\s+)?(?:(?:professional|relevant|specialized|related|prior)\s+)?"
    r"(?:(?:software|systems?|engineering|it|technical|work|industry)\s+){0,3}"
    r"(?:experience|exp\.?)",
    re.I,
)
_REQ_YEARS_ALT_RE = re.compile(
    r"(?:minimum|at\s+least|require[sd]?)\s+(?:of\s+)?(?P<n>\d+)\s*\+?\s*"
    r"(?:years?|yrs?)",
    re.I,
)
# Fallback: any "N+ years" near experience wording in a short window
_REQ_YEARS_LOOSE_RE = re.compile(
    r"(?P<n>\d+)\s*\+?\s*(?:years?|yrs?)\b(?=[^\n.]{0,40}\bexperience\b)",
    re.I,
)
_DEGREE_REQ_RE = re.compile(
    r"\b(?:bachelor(?:'s)?|master(?:'s)?|associate(?:'s)?|doctorate|ph\.?d\.?|"
    r"b\.?s\.?|b\.?a\.?|m\.?s\.?|m\.?a\.?|m\.?b\.?a\.?|j\.?d\.?|"
    r"high\s+school|ged)\b"
    r"(?:\s+(?:degree|diploma))?"
    r"(?:\s+(?:in|of)\s+[A-Za-z][A-Za-z\s&/,]{2,50})?",
    re.I,
)
_TITLE_LINE_RE = re.compile(
    r"^(?:position(?:\s+title)?|job\s+title|title|vacancy(?:\s+title)?|"
    r"announcement(?:\s+title)?)\s*[:\-]\s*(.+)$",
    re.I,
)
_SERIES_RE = re.compile(
    r"\b(?:GS|GG|GL|ZA|ZP)-?\s*(\d{4})\s*(?:[/\-]\s*)?(?:grade\s*)?(\d{1,2})(?:\s*[-–—]\s*(\d{1,2}))?\b",
    re.I,
)
_ANNOUNCEMENT_NUM_RE = re.compile(
    r"\b(?:announcement|vacancy)\s*(?:number|no\.?|#)?\s*[:\-]?\s*"
    r"([A-Z0-9][A-Z0-9\-_/]{4,})\b",
    re.I,
)


class VacancyAnnouncement(BaseModel):
    """Parsed vacancy / job posting used to rate candidates."""

    title: str | None = None
    agency_or_org: str | None = None
    series_grade: str | None = None
    announcement_number: str | None = None
    location: str | None = None

    summary: str | None = None
    duties: list[str] = Field(default_factory=list)

    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    required_years: int | None = None
    education_requirements: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)  # role / domain phrases

    source_path: str | None = None
    source_name: str | None = None
    raw_text: str = ""
    section_texts: dict[str, str] = Field(default_factory=dict)
    parse_notes: list[str] = Field(default_factory=list)


def _normalize_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in (text or "").splitlines():
        line = collapse_ws(raw)
        if line:
            lines.append(line)
    return lines


def _section_key(line: str) -> str | None:
    s = line.strip().rstrip(":").strip()
    if len(s) > 60 or len(s.split()) > 8:
        return None
    if not _SECTION_RE.match(s):
        return None
    key = s.casefold()
    if "preferred" in key or "desired" in key:
        return "preferred"
    if "specialized" in key or "required experience" in key or "minimum qual" in key:
        return "requirements"
    if "requirement" in key or "qualification" in key:
        return "requirements"
    if "dut" in key or "responsib" in key:
        return "duties"
    if "education" in key:
        return "education"
    if "ksa" in key or "knowledge" in key:
        return "ksa"
    if "evaluat" in key:
        return "evaluation"
    if "summary" in key or "overview" in key or "about the" in key:
        return "summary"
    return "other"


def _split_sections(lines: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    header: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        key = _section_key(line)
        if key is not None:
            current = key
            sections.setdefault(current, [])
            continue
        if current is None:
            header.append(line)
        else:
            sections[current].append(line)
    return header, sections


def _mine_skills(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    lower = text
    # Longer phrases first
    for skill in sorted(_SKILL_LEXICON, key=len, reverse=True):
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(skill)}(?![A-Za-z0-9])", re.I)
        if pat.search(lower):
            k = skill.casefold()
            if k not in seen:
                seen.add(k)
                found.append(skill)
    return found


def _mine_list_items(lines: list[str]) -> list[str]:
    items: list[str] = []
    for line in lines:
        t = re.sub(r"^[\s]*[•●○◦▪▸►\-\*]|\d+[.)]\s+", "", line).strip()
        if not t:
            continue
        # Comma-separated skill rows
        if "," in t and len(t) < 200 and not t.endswith("."):
            for part in re.split(r"[,;/|]", t):
                p = part.strip()
                if 1 < len(p) <= 48:
                    items.append(p)
        else:
            items.append(t)
    # de-dupe
    out: list[str] = []
    seen: set[str] = set()
    for i in items:
        k = i.casefold()
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def _guess_title(header: list[str], full_text: str) -> str | None:
    for line in header[:12]:
        m = _TITLE_LINE_RE.match(line)
        if m:
            return collapse_ws(m.group(1))
    # USAJobs-style first substantial line
    for line in header[:8]:
        if _SERIES_RE.search(line) or _ANNOUNCEMENT_NUM_RE.search(line):
            continue
        if re.search(r"@|http|phone|email", line, re.I):
            continue
        if 8 <= len(line) <= 100 and not line.endswith("."):
            return line
    # "Hiring a Senior Python Engineer" patterns
    m = re.search(
        r"(?:hiring|seeking|looking for|position:?)\s+(?:an?\s+)?([A-Z][^\n.]{5,80})",
        full_text,
        re.I,
    )
    if m:
        return collapse_ws(m.group(1))
    return None


def _required_years(text: str) -> int | None:
    years: list[int] = []
    for rx in (_REQ_YEARS_RE, _REQ_YEARS_ALT_RE, _REQ_YEARS_LOOSE_RE):
        for m in rx.finditer(text):
            try:
                years.append(int(m.group("n")))
            except ValueError:
                pass
    if not years:
        return None
    # Prefer specialized experience numbers; take max as bar
    return max(y for y in years if 1 <= y <= 20)


def _education_reqs(text: str, edu_lines: list[str]) -> list[str]:
    blob = "\n".join(edu_lines) if edu_lines else text
    # Drop "Master's preferred" style lines from *required* education
    cleaned_lines: list[str] = []
    for line in blob.splitlines():
        if re.search(r"(?i)\bpreferred\b|\bnice\s+to\s+have\b|\ba\s+plus\b", line):
            # Keep only if it also states a hard requirement on the same line
            if not re.search(r"(?i)\brequired\b|\bmust\b|\bminimum\b", line):
                continue
        cleaned_lines.append(line)
    cleaned = "\n".join(cleaned_lines) if cleaned_lines else blob
    found = [collapse_ws(m.group(0)) for m in _DEGREE_REQ_RE.finditer(cleaned)]
    out: list[str] = []
    seen: set[str] = set()
    for f in found:
        k = f.casefold()
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out[:12]


def _role_keywords(title: str | None, duties: list[str], summary: str | None) -> list[str]:
    words: list[str] = []
    blob = " ".join(filter(None, [title or "", summary or "", " ".join(duties[:8])]))
    # Capture multi-word role phrases
    for m in re.finditer(
        r"\b(?:senior|junior|lead|staff|principal)?\s*"
        r"(?:software|systems?|network|security|data|cloud|devops|sre|"
        r"frontend|backend|full[-\s]?stack|database|help\s*desk|"
        r"project|program|it|information\s+technology)?\s*"
        r"(?:engineer|developer|administrator|analyst|architect|manager|"
        r"specialist|officer|scientist|technician|director)\b",
        blob,
        re.I,
    ):
        words.append(collapse_ws(m.group(0)))
    # Domain nouns
    for m in re.finditer(
        r"\b(?:court|judicial|federal|healthcare|finance|fintech|government|"
        r"defense|education|retail|saas|infrastructure|platform|automation|"
        r"observability|compliance|privacy|accessibility)\b",
        blob,
        re.I,
    ):
        words.append(m.group(0))
    out: list[str] = []
    seen: set[str] = set()
    for w in words:
        k = w.casefold()
        if k not in seen:
            seen.add(k)
            out.append(w)
    return out[:20]


def parse_vacancy_text(
    text: str,
    *,
    source_path: str | None = None,
    source_name: str | None = None,
    max_raw: int = 60_000,
) -> VacancyAnnouncement:
    """Rule-based parse of a vacancy announcement / job description."""
    raw = (text or "").strip()
    if len(raw) > max_raw:
        raw = raw[: max_raw - 1] + "…"
    lines = _normalize_lines(raw)
    header, sections = _split_sections(lines)

    title = _guess_title(header, raw)
    series = None
    sm = _SERIES_RE.search(raw)
    if sm:
        grades = sm.group(2)
        if sm.group(3):
            grades = f"{sm.group(2)}-{sm.group(3)}"
        series = f"GS-{sm.group(1)}-{grades}" if sm.group(0).upper().startswith("GS") else collapse_ws(sm.group(0))

    ann = None
    am = _ANNOUNCEMENT_NUM_RE.search(raw)
    if am:
        ann = am.group(1)

    location = None
    loc_m = re.search(
        r"(?:location|duty\s+station)\s*[:\-]\s*([A-Za-z0-9 ,.\-/]+)",
        raw,
        re.I,
    )
    if loc_m:
        location = collapse_ws(loc_m.group(1))[:80]
    else:
        loc2 = re.search(
            r"\b([A-Z][a-zA-Z .]+,\s*[A-Z]{2})\b",
            "\n".join(header[:10]),
        )
        if loc2:
            location = loc2.group(1)

    duties = _mine_list_items(sections.get("duties") or [])[:20]
    summary_lines = sections.get("summary") or []
    summary = " ".join(summary_lines) if summary_lines else None
    if summary and len(summary) > 1500:
        summary = summary[:1499].rstrip() + "…"
    if not summary and header:
        # First paragraph-ish after title
        para = [ln for ln in header[1:6] if len(ln) > 40]
        if para:
            summary = " ".join(para)[:1200]

    req_blob = "\n".join(
        (sections.get("requirements") or [])
        + (sections.get("ksa") or [])
        + (sections.get("evaluation") or [])
    )
    pref_blob = "\n".join(sections.get("preferred") or [])
    full_for_skills = raw

    required_skills = _mine_skills(req_blob or full_for_skills)
    preferred_skills = _mine_skills(pref_blob) if pref_blob else []
    # Skills only in duties/summary but not requirements → preferred-ish
    duty_skills = _mine_skills("\n".join(duties) + "\n" + (summary or ""))
    for s in duty_skills:
        if s.casefold() not in {x.casefold() for x in required_skills}:
            if s.casefold() not in {x.casefold() for x in preferred_skills}:
                preferred_skills.append(s)

    # Explicit "Required skills:" lines
    for line in lines:
        if re.match(r"(?i)^(?:required\s+)?skills?\s*:", line):
            for part in re.split(r"[,;/|]", line.split(":", 1)[-1]):
                p = part.strip()
                if p and len(p) <= 48:
                    if p.casefold() not in {x.casefold() for x in required_skills}:
                        required_skills.append(p)

    years = _required_years(req_blob or raw)
    edu = _education_reqs(raw, sections.get("education") or [])
    keywords = _role_keywords(title, duties, summary)

    notes: list[str] = []
    if not title:
        notes.append("title_not_detected")
    if not required_skills:
        notes.append("no_skills_mined")
    if years is None:
        notes.append("years_not_detected")

    return VacancyAnnouncement(
        title=title,
        agency_or_org=None,
        series_grade=series,
        announcement_number=ann,
        location=location,
        summary=summary,
        duties=duties,
        required_skills=required_skills[:40],
        preferred_skills=preferred_skills[:40],
        required_years=years,
        education_requirements=edu,
        keywords=keywords,
        source_path=source_path,
        source_name=source_name,
        raw_text=raw,
        section_texts={k: "\n".join(v) for k, v in sections.items() if v},
        parse_notes=notes,
    )


def load_vacancy(path: str | Path, *, max_pages: int = 20) -> VacancyAnnouncement:
    """Load vacancy announcement from PDF/DOCX/TXT/MD."""
    p = Path(path).expanduser().resolve()
    extracted = load_document(p, max_pages=max_pages)
    return parse_vacancy_text(
        extracted.full_text,
        source_path=str(p),
        source_name=p.name,
    )
