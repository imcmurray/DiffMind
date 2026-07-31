"""Batch candidate/resume normalization → LLM-ready corpus + vacancy ratings."""

from diffmind.candidates.models import CandidateCorpus, CandidateProfile, CandidateRating
from diffmind.candidates.pipeline import build_candidate_corpus
from diffmind.candidates.vacancy import VacancyAnnouncement

__all__ = [
    "CandidateCorpus",
    "CandidateProfile",
    "CandidateRating",
    "VacancyAnnouncement",
    "build_candidate_corpus",
]
