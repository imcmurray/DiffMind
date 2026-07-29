from __future__ import annotations

from diffmind.models.llm_io import LLMMemoryFragment
from diffmind.models.memory import (
    Claim,
    DocumentMemory,
    Entity,
    EntityType,
    Fact,
    FactSource,
    FactType,
    ImpactHint,
)


def apply_memory_fragment(mem: DocumentMemory, frag: LLMMemoryFragment) -> DocumentMemory:
    """Merge LLM enrich fragment into structure-only memory (mutates copy fields)."""
    if frag.document_level:
        dl = frag.document_level
        if dl.title and mem.profile.title_source in ("filename",):
            mem.profile.title = dl.title
            mem.profile.title_source = "llm"
        if dl.human_summary:
            mem.profile.human_summary = dl.human_summary[:1600]
        if dl.doc_type:
            mem.profile.doc_type = dl.doc_type

    facts_by_key = {f.fact_key: f for f in mem.fact_ledger}
    next_fact_i = len(mem.fact_ledger)
    next_ent = len(mem.entity_index)

    for sec_out in frag.sections:
        sec = mem.sections.get(sec_out.section_id)
        if not sec:
            continue
        if sec_out.summary:
            sec.summary = sec_out.summary[:1200]
        if sec_out.semantic_tags:
            sec.semantic_tags = sec_out.semantic_tags[:20]

        discard = {d.candidate_key for d in sec_out.discarded_candidate_keys}
        if discard:
            mem.fact_ledger = [f for f in mem.fact_ledger if f.fact_key not in discard]
            sec.fact_ids = [fid for fid in sec.fact_ids if not any(
                f.fact_id == fid and f.fact_key in discard for f in facts_by_key.values()
            )]
            facts_by_key = {f.fact_key: f for f in mem.fact_ledger}

        for upd in sec_out.fact_updates:
            if not upd.candidate_key or upd.candidate_key not in facts_by_key:
                continue
            f = facts_by_key[upd.candidate_key]
            f.label = upd.label or f.label
            if upd.value_normalized:
                f.value_normalized = upd.value_normalized
            if upd.unit:
                f.unit = upd.unit
            f.impact_hint = upd.impact_hint
            f.confidence = upd.confidence

        for nf in sec_out.new_facts:
            if nf.fact_type not in (FactType.OBLIGATION, FactType.DEFINITION, FactType.OTHER):
                continue
            from diffmind.memory.fact_identity import make_fact_key

            raw = nf.value_raw or nf.context_snippet or nf.label
            key, ch, snip = make_fact_key(
                nf.fact_type, raw, sec.body_text, 0, min(len(sec.body_text), 40), "span"
            )
            fact = Fact(
                fact_id=f"f_llm_{next_fact_i}",
                fact_key=key,
                fact_type=nf.fact_type,
                label=nf.label,
                value_raw=raw[:200],
                value_normalized=nf.value_normalized,
                unit=nf.unit,
                section_id=sec.section_id,
                context_snippet=snip,
                context_hash=ch,
                impact_hint=nf.impact_hint,
                confidence=nf.confidence,
                source=FactSource.LLM,
            )
            next_fact_i += 1
            mem.fact_ledger.append(fact)
            sec.fact_ids.append(fact.fact_id)
            facts_by_key[fact.fact_key] = fact

        if sec_out.key_claims:
            sec.key_claims = [
                Claim(
                    claim_id=f"c_{sec.section_id}_{i}",
                    text=c.text[:400],
                    section_id=sec.section_id,
                    polarity=c.polarity,
                    impact_hint=c.impact_hint,
                    source="llm",
                )
                for i, c in enumerate(sec_out.key_claims[:12])
            ]

        for ent in sec_out.entities:
            nn = ent.name.casefold().strip()
            existing = next((e for e in mem.entity_index if e.name_normalized == nn), None)
            if existing:
                if sec.section_id not in existing.section_ids:
                    existing.section_ids.append(sec.section_id)
                existing.mentions += 1
            else:
                mem.entity_index.append(
                    Entity(
                        entity_id=f"e_{next_ent}",
                        name=ent.name,
                        name_normalized=nn,
                        entity_type=ent.entity_type if isinstance(ent.entity_type, EntityType) else EntityType.OTHER,
                        section_ids=[sec.section_id],
                    )
                )
                next_ent += 1

    mem.meta.enrich_mode = "llm"
    return mem
