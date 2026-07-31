from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from diffmind.compare.align import align_sections
from diffmind.compare.entity_diff import diff_entities
from diffmind.compare.fact_diff import diff_facts
from diffmind.compare.merge import merge_changes
from diffmind.compare.prioritize import prioritize
from diffmind.compare.semantic import heuristic_semantic_changes, llm_semantic_changes
from diffmind.compare.table_diff import diff_tables
from diffmind.llm.base import LLMClient
from diffmind.models.delta import ChangeClass, ChangeItem, ChangeReport
from diffmind.models.memory import DocumentMemory, ImpactHint
from diffmind.report.narrative import polish_report_offline
from diffmind.util.similarity import token_set_ratio
from diffmind.util.text import collapse_ws, with_section_heading


def fingerprint_similarity(old: DocumentMemory, new: DocumentMemory) -> float:
    title_sim = token_set_ratio(old.profile.title or "", new.profile.title or "")
    old_h1 = [
        s.title
        for s in sorted(old.sections.values(), key=lambda x: x.order_index)
        if s.level == 1
    ][:15]
    new_h1 = [
        s.title
        for s in sorted(new.sections.values(), key=lambda x: x.order_index)
        if s.level == 1
    ][:15]
    if not old_h1 and not new_h1:
        outline_sim = 1.0
    elif not old_h1 or not new_h1:
        outline_sim = 0.0
    else:
        scores = []
        for t in old_h1:
            scores.append(max(token_set_ratio(t, u) for u in new_h1))
        outline_sim = sum(scores) / len(scores)
    page_sim = 1.0 - min(
        1.0, abs(old.meta.page_count - new.meta.page_count) / max(old.meta.page_count, 1)
    )
    return 0.45 * title_sim + 0.40 * outline_sim + 0.15 * page_sim


def compare_memories(
    old: DocumentMemory,
    new: DocumentMemory,
    *,
    align_min_score: float = 0.55,
    identity_warn_threshold: float = 0.45,
    force: bool = False,
    llm_client: LLMClient | None = None,
    require_llm: bool = False,
) -> ChangeReport:
    sim = fingerprint_similarity(old, new)
    identity_warning = sim < identity_warn_threshold
    warnings: list[str] = []
    llm_used = False

    alignment = align_sections(old, new, min_score=align_min_score)
    changes: list[ChangeItem] = []
    n = 0
    unchanged = 0

    for entry in alignment:
        if entry.match_type == "added" and entry.new_id:
            sec = new.sections[entry.new_id]
            body = (sec.body_text or sec.text_preview or sec.summary or "").strip()
            # Include heading so After panel + PDF highlight cover "5. Electronic Service"
            # as well as the body lines under it.
            after = with_section_heading(sec.title, body) or None
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.SECTION_ADDED,
                    impact=ImpactHint.MEDIUM,
                    title=f"Section added: {sec.title}",
                    description=sec.summary or sec.title,
                    after=after,
                    section_new=entry.new_id,
                    source_stage="align",
                )
            )
            n += 1
        elif entry.match_type == "removed" and entry.old_id:
            sec = old.sections[entry.old_id]
            body = (sec.body_text or sec.text_preview or sec.summary or "").strip()
            before = with_section_heading(sec.title, body) or None
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.SECTION_REMOVED,
                    impact=ImpactHint.MEDIUM,
                    title=f"Section removed: {sec.title}",
                    description=sec.summary or sec.title,
                    before=before,
                    section_old=entry.old_id,
                    source_stage="align",
                )
            )
            n += 1
        elif entry.match_type == "aligned" and entry.old_id and entry.new_id:
            osec = old.sections[entry.old_id]
            nsec = new.sections[entry.new_id]
            title_sim = token_set_ratio(collapse_ws(osec.title), collapse_ws(nsec.title))
            preview_sim = token_set_ratio(osec.text_preview[:300], nsec.text_preview[:300])
            if title_sim < 0.50 and preview_sim >= 0.60:
                changes.append(
                    ChangeItem(
                        change_id=f"ch_{n}",
                        change_class=ChangeClass.SECTION_RENAMED,
                        impact=ImpactHint.LOW,
                        title=f"Section renamed: {osec.title} → {nsec.title}",
                        description="Title changed with similar body",
                        before=osec.title,
                        after=nsec.title,
                        section_old=entry.old_id,
                        section_new=entry.new_id,
                        source_stage="align",
                    )
                )
                n += 1
            if osec.text_digest == nsec.text_digest:
                unchanged += 1

    # reorder (cap 5)
    matched = [
        (e.old_id, e.new_id)
        for e in alignment
        if e.match_type == "aligned" and e.old_id and e.new_id
    ]
    reorders = 0
    for oid, nid in matched:
        if reorders >= 5:
            break
        osec, nsec = old.sections[oid], new.sections[nid]
        if osec.order_index != nsec.order_index and abs(osec.order_index - nsec.order_index) > 0:
            # only if relative rank among matched changed substantially
            old_rank = sorted(matched, key=lambda p: old.sections[p[0]].order_index)
            new_rank = sorted(matched, key=lambda p: new.sections[p[1]].order_index)
            if old_rank != new_rank:
                changes.append(
                    ChangeItem(
                        change_id=f"ch_{n}",
                        change_class=ChangeClass.SECTION_REORDERED,
                        impact=ImpactHint.LOW,
                        title=f"Section reordered: {nsec.title}",
                        description=f"order {osec.order_index} → {nsec.order_index}",
                        section_old=oid,
                        section_new=nid,
                        source_stage="align",
                    )
                )
                n += 1
                reorders += 1

    fact_changes = diff_facts(old, new, alignment, start_id=n)
    n += len(fact_changes)
    stage12 = changes + fact_changes
    stage12.extend(diff_tables(old, new, start_id=n))
    n = len(stage12)
    stage12.extend(diff_entities(old, new, start_id=n))
    n = len(stage12)

    # Stage 3 semantic
    semantic: list[ChangeItem] = []
    if llm_client is not None:
        try:
            semantic = llm_semantic_changes(
                old, new, alignment, stage12, llm_client, start_id=n
            )
            llm_used = True
        except Exception as e:
            warnings.append(f"LLM semantic failed ({e}); using heuristic semantic pass.")
            semantic = heuristic_semantic_changes(old, new, alignment, stage12, start_id=n)
    else:
        if require_llm:
            raise RuntimeError("LLM required but no client available")
        semantic = heuristic_semantic_changes(old, new, alignment, stage12, start_id=n)
        warnings.append("Offline compare: heuristic semantic pass (no LLM).")

    merged = merge_changes(stage12, semantic)
    merged = prioritize(merged)
    stats = dict(Counter(c.change_class.value for c in merged))

    if identity_warning:
        warnings.append(
            f"Documents may be unrelated (similarity={sim:.2f} < {identity_warn_threshold})."
            + (" Compared with --force." if force else "")
        )

    report = ChangeReport(
        old_memory_id=old.meta.memory_id,
        new_memory_id=new.meta.memory_id,
        new_content_hash=new.meta.content_hash,
        generated_at=datetime.now(timezone.utc),
        fingerprint_similarity=sim,
        identity_warning=identity_warning,
        executive_summary="",
        changes=merged,
        unchanged_section_count=unchanged,
        stats=stats,
        warnings=warnings,
        llm_used=llm_used,
    )
    return polish_report_offline(report)
