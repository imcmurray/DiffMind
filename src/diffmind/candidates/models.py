from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

CANDIDATE_SCHEMA_VERSION = 1


class ContactInfo(BaseModel):
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    location: str | None = None


class WorkExperience(BaseModel):
    title: str | None = None
    organization: str | None = None
    location: str | None = None
    start: str | None = None
    end: str | None = None
    is_current: bool = False
    bullets: list[str] = Field(default_factory=list)
    raw: str | None = None


class Education(BaseModel):
    degree: str | None = None
    field: str | None = None
    institution: str | None = None
    location: str | None = None
    start: str | None = None
    end: str | None = None
    details: list[str] = Field(default_factory=list)
    raw: str | None = None


class CandidateProfile(BaseModel):
    """Standardized, LLM-ready view of one resume/CV."""

    candidate_id: str
    source_path: str
    source_name: str
    source_format: Literal["pdf", "docx", "text", "unknown"] = "unknown"

    full_name: str | None = None
    headline: str | None = None
    summary: str | None = None
    contact: ContactInfo = Field(default_factory=ContactInfo)

    skills: list[str] = Field(default_factory=list)
    experience: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)

    section_texts: dict[str, str] = Field(
        default_factory=dict,
        description="Normalized section name → raw section body",
    )
    raw_text: str = Field(
        default="",
        description="Full extracted text (may be truncated for large files)",
    )
    content_hash: str = ""
    extraction_mode: Literal["rules", "llm", "hybrid"] = "rules"
    confidence: float = Field(ge=0.0, le=1.0, default=0.6)
    warnings: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)


class FailedCandidate(BaseModel):
    source_path: str
    error: str


class ScoreBreakdown(BaseModel):
    """Component scores on a 0–100 scale."""

    skills: float = 0.0
    years: float = 0.0
    title: float = 0.0
    education: float = 0.0


class CandidateRating(BaseModel):
    """How well one candidate matches a vacancy (offline rules or later LLM)."""

    candidate_id: str
    full_name: str | None = None
    source_name: str = ""
    overall_score: float = Field(ge=0.0, le=100.0, default=0.0)
    band: Literal["strong", "good", "partial", "weak"] = "weak"
    rank: int = 0
    breakdown: ScoreBreakdown = Field(default_factory=ScoreBreakdown)
    required_skills_matched: list[str] = Field(default_factory=list)
    required_skills_missing: list[str] = Field(default_factory=list)
    preferred_skills_matched: list[str] = Field(default_factory=list)
    preferred_skills_missing: list[str] = Field(default_factory=list)
    estimated_years: float | None = None
    required_years: int | None = None
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    rationale: str = ""
    method: Literal["rules", "llm", "hybrid"] = "rules"


class CandidateCorpus(BaseModel):
    """Batch of standardized candidates ready for LLM ranking/filtering."""

    schema_version: int = CANDIDATE_SCHEMA_VERSION
    corpus_id: str
    generated_at: datetime
    source_paths: list[str] = Field(default_factory=list)
    candidate_count: int = 0
    failed_count: int = 0
    candidates: list[CandidateProfile] = Field(default_factory=list)
    failed: list[FailedCandidate] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    # Populated when a vacancy announcement is provided (VacancyAnnouncement)
    vacancy: Any | None = Field(
        default=None,
        description="Parsed vacancy when rating was run",
    )
    ratings: list[CandidateRating] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        self.candidate_count = len(self.candidates)
        self.failed_count = len(self.failed)
