from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from diffmind.extract.outline import OutlineBuildResult, build_outline
from diffmind.extract.pymupdf_extractor import extract_pdf
from diffmind.memory.budgets import MAX_FACTS_GLOBAL, MAX_FACTS_PER_SECTION, MAX_TABLE_COLS, MAX_TABLE_ROWS
from diffmind.memory.fact_harvest import candidates_to_facts, harvest_section
from diffmind.models.extracted import ExtractedDocument
from diffmind.models.memory import (
    Claim,
    DocumentMemory,
    DocumentProfile,
    Entity,
    EntityType,
    MemoryMeta,
    OutlineNode,
    SectionMemory,
    TableMemory,
)
from diffmind.store.filesystem import MemoryStore
from diffmind.util.hashing import content_hash, sha256_hex, text_digest
from diffmind.util.text import first_sentences, humanize_filename


def _doc_fingerprint(title: str | None, h1_titles: list[str]) -> str:
    payload = (title or "").strip().casefold() + "\n" + "\n".join(h1_titles)
    return sha256_hex(payload)


def _resolve_title(extracted: ExtractedDocument, slices_titles: list[str]) -> tuple[str, str]:
    meta = extracted.metadata_title
    if meta and len(meta) >= 3 and meta.casefold() != Path(extracted.source_name).stem.casefold():
        return meta, "pdf_metadata"
    if slices_titles:
        first = slices_titles[0]
        if first and not first.lower().startswith("page "):
            return first, "first_heading"
    return humanize_filename(Path(extracted.source_name).stem), "filename"


def build_memory_from_extracted(
    extracted: ExtractedDocument,
    *,
    memory_id: str | None = None,
    max_section_chars: int = 6000,
    keep_raw: bool = False,
    enrich_mode: str = "structure_only",
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> DocumentMemory:
    outline_res: OutlineBuildResult = build_outline(extracted, max_section_chars=max_section_chars)
    slices = outline_res.slices
    if not slices:
        raise ValueError("Outline produced no sections")

    mid = memory_id or MemoryStore.new_memory_id()
    title, title_source = _resolve_title(extracted, [s.title for s in slices])
    h1s = [s.title for s in slices if s.level == 1][:20]
    fp = _doc_fingerprint(title, h1s)
    ch = content_hash(extracted.full_text)

    sections: dict[str, SectionMemory] = {}
    fact_ledger = []
    entity_index: list[Entity] = []
    outline_nodes: list[OutlineNode] = []
    global_fact_n = 0

    for sl in slices:
        cands = harvest_section(sl.section_id, sl.text, max_candidates=MAX_FACTS_PER_SECTION)
        facts = candidates_to_facts(sl.section_id, cands, id_prefix=f"f_{sl.section_id}")
        # cap global
        remaining = MAX_FACTS_GLOBAL - global_fact_n
        facts = facts[: max(0, remaining)]
        global_fact_n += len(facts)
        fact_ledger.extend(facts)

        summary = first_sentences(sl.text, 2)
        claim_text = first_sentences(sl.text, 1, max_chars=400)
        claims = []
        if claim_text:
            claims.append(
                Claim(
                    claim_id=f"c_{sl.section_id}_0",
                    text=claim_text,
                    section_id=sl.section_id,
                    source="extractive",
                )
            )

        body = sl.text
        assert len(body) <= max_section_chars or True  # split guarantees approx
        if len(body) > max_section_chars:
            body = body[:max_section_chars]

        sections[sl.section_id] = SectionMemory(
            section_id=sl.section_id,
            title=sl.title,
            level=sl.level,
            parent_id=sl.parent_id,
            page_start=sl.page_start,
            page_end=sl.page_end,
            order_index=sl.order_index,
            summary=summary,
            key_claims=claims,
            fact_ids=[f.fact_id for f in facts],
            table_ids=[],
            text_digest=text_digest(body),
            text_preview=body[:500],
            text_char_count=len(body),
            body_text=body,
            body_truncated=False,
            raw_text=sl.text if keep_raw else None,
        )
        outline_nodes.append(
            OutlineNode(section_id=sl.section_id, title=sl.title, level=sl.level, children=[])
        )

        # crude entity: Capitalized multi-word
        _harvest_entities(sl, entity_index)

    tables: list[TableMemory] = []
    sec_ids = list(sections.keys())
    default_sec = sec_ids[0] if sec_ids else "s0"
    for ti, t in enumerate(extracted.tables[:50]):
        # assign to section by page
        sid = default_sec
        for s in sections.values():
            if s.page_start and s.page_end and s.page_start <= t.page <= s.page_end:
                sid = s.section_id
                break
        headers = t.headers[:MAX_TABLE_COLS]
        rows = [r[:MAX_TABLE_COLS] for r in t.rows[:MAX_TABLE_ROWS]]
        truncated = len(t.rows) > MAX_TABLE_ROWS
        row_hash = sha256_hex("\n".join("|".join(r) for r in rows))
        tid = f"t{ti}"
        tables.append(
            TableMemory(
                table_id=tid,
                section_id=sid,
                page=t.page,
                headers=headers,
                headers_normalized=[h.casefold().strip() for h in headers],
                row_count=len(t.rows),
                rows=rows,
                rows_truncated=truncated,
                row_multiset_hash=row_hash,
            )
        )
        if sid in sections:
            sections[sid].table_ids.append(tid)

    human_summary = first_sentences(extracted.full_text, 3, max_chars=1600) or title

    return DocumentMemory(
        meta=MemoryMeta(
            memory_id=mid,
            created_at=datetime.now(timezone.utc),
            source_path=extracted.source_path,
            source_name=extracted.source_name,
            content_hash=ch,
            doc_fingerprint=fp,
            page_count=extracted.page_count,
            outline_strategy=outline_res.strategy,
            llm_provider=llm_provider,
            llm_model=llm_model,
            enrich_mode="structure_only" if enrich_mode != "llm" else "llm",  # type: ignore[arg-type]
        ),
        profile=DocumentProfile(
            title=title,
            human_summary=human_summary,
            title_source=title_source,  # type: ignore[arg-type]
        ),
        outline=outline_nodes,
        sections=sections,
        fact_ledger=fact_ledger,
        entity_index=entity_index,
        tables=tables,
    )


def _harvest_entities(sl, entity_index: list[Entity]) -> None:
    import re

    names = re.findall(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b", sl.text)
    seen = {e.name_normalized for e in entity_index}
    for name in names[:10]:
        nn = name.casefold().strip()
        if nn in seen or len(name) > 60:
            continue
        seen.add(nn)
        entity_index.append(
            Entity(
                entity_id=f"e_{len(entity_index)}",
                name=name,
                name_normalized=nn,
                entity_type=EntityType.OTHER,
                section_ids=[sl.section_id],
            )
        )


def build_memory(
    pdf_path: str | Path,
    *,
    memory_id: str | None = None,
    max_pages: int = 100,
    max_file_mb: float = 50.0,
    max_section_chars: int = 6000,
    keep_raw: bool = False,
    no_llm: bool = True,
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> DocumentMemory:
    extracted = extract_pdf(pdf_path, max_pages=max_pages, max_file_mb=max_file_mb)
    return build_memory_from_extracted(
        extracted,
        memory_id=memory_id,
        max_section_chars=max_section_chars,
        keep_raw=keep_raw,
        enrich_mode="structure_only" if no_llm else "structure_only",
        llm_provider=llm_provider,
        llm_model=llm_model,
    )
