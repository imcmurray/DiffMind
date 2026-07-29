from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from diffmind.models.memory import EntityType, FactType, ImpactHint


class LLMFactOut(BaseModel):
    candidate_key: str | None = None
    fact_type: FactType
    label: str
    value_raw: str | None = None
    value_normalized: str | None = None
    unit: str | None = None
    impact_hint: ImpactHint = ImpactHint.UNKNOWN
    confidence: float = 0.8
    context_snippet: str | None = None


class LLMClaimOut(BaseModel):
    text: str
    polarity: Literal["asserts", "requires", "prohibits", "allows", "notes"] = "asserts"
    impact_hint: ImpactHint = ImpactHint.UNKNOWN


class LLMEntityOut(BaseModel):
    name: str
    entity_type: EntityType
    aliases: list[str] = Field(default_factory=list)


class LLMDiscardOut(BaseModel):
    candidate_key: str
    reason: str = ""


class LLMSectionOut(BaseModel):
    section_id: str
    summary: str | None = None
    key_claims: list[LLMClaimOut] = Field(default_factory=list)
    fact_updates: list[LLMFactOut] = Field(default_factory=list)
    new_facts: list[LLMFactOut] = Field(default_factory=list)
    discarded_candidate_keys: list[LLMDiscardOut] = Field(default_factory=list)
    entities: list[LLMEntityOut] = Field(default_factory=list)
    semantic_tags: list[str] = Field(default_factory=list)


class LLMDocumentLevel(BaseModel):
    title: str | None = None
    human_summary: str | None = None
    doc_type: str | None = None


class LLMMemoryFragment(BaseModel):
    document_level: LLMDocumentLevel | None = None
    sections: list[LLMSectionOut] = Field(default_factory=list)


class LLMChangeOut(BaseModel):
    change_class: str
    impact: ImpactHint = ImpactHint.UNKNOWN
    title: str
    description: str = ""
    why_it_matters: str | None = None
    section_old: str | None = None
    section_new: str | None = None
    before: str | None = None
    after: str | None = None
    relates_to_fact_key: str | None = None


class LLMCompareResult(BaseModel):
    changes: list[LLMChangeOut] = Field(default_factory=list)
    confirmed_unchanged_section_ids: list[str] = Field(default_factory=list)


class LLMReportResult(BaseModel):
    executive_summary: str = ""
    executive_bullets: list[str] = Field(default_factory=list)
    narrative_sections: list[dict] = Field(default_factory=list)
