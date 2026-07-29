from __future__ import annotations

import json
import logging

from diffmind.compare.align import AlignmentEntry
from diffmind.llm.base import ChatMessage, LLMClient, LLMError
from diffmind.llm.parse import chat_json
from diffmind.memory.prompts import COMPARE_SYSTEM
from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.llm_io import LLMCompareResult
from diffmind.models.memory import DocumentMemory, ImpactHint
from diffmind.util.diff_snip import compact_text_diff

log = logging.getLogger(__name__)


def should_skip_semantic(
    old_sec_id: str,
    new_sec_id: str,
    old: DocumentMemory,
    new: DocumentMemory,
    stage2_for_pair: bool,
) -> bool:
    """Skip iff digests equal AND no Stage 2 hits AND claims equal."""
    o = old.sections[old_sec_id]
    n = new.sections[new_sec_id]
    if o.text_digest != n.text_digest:
        return False
    if stage2_for_pair:
        return False
    o_claims = {c.text.casefold() for c in o.key_claims}
    n_claims = {c.text.casefold() for c in n.key_claims}
    return o_claims == n_claims


def heuristic_semantic_changes(
    old: DocumentMemory,
    new: DocumentMemory,
    alignment: list[AlignmentEntry],
    stage2: list[ChangeItem],
    *,
    start_id: int = 0,
) -> list[ChangeItem]:
    """Offline semantic-ish pass: digest differs → section_modified."""
    changes: list[ChangeItem] = []
    n = start_id
    stage2_pairs = {
        (c.section_old, c.section_new)
        for c in stage2
        if c.section_old and c.section_new
    }
    for e in alignment:
        if e.match_type != "aligned" or not e.old_id or not e.new_id:
            continue
        o = old.sections[e.old_id]
        nw = new.sections[e.new_id]
        has_s2 = (e.old_id, e.new_id) in stage2_pairs or any(
            c.section_old == e.old_id or c.section_new == e.new_id for c in stage2
        )
        if should_skip_semantic(e.old_id, e.new_id, old, new, has_s2):
            continue
        if o.text_digest == nw.text_digest:
            continue

        # Only the parts that actually differ — not the whole section
        hunks = compact_text_diff(o.body_text, nw.body_text, max_hunks=12)
        if not hunks:
            continue

        obl_words = ("must", "shall", "required", "may not", "obligat")
        o_low, n_low = o.body_text.casefold(), nw.body_text.casefold()
        base_cls = ChangeClass.SECTION_MODIFIED
        base_impact = ImpactHint.MEDIUM
        if any(w in o_low or w in n_low for w in obl_words) and not has_s2:
            base_cls = ChangeClass.SEMANTIC_SHIFT
            base_impact = ImpactHint.HIGH

        multi = len(hunks) > 1
        for hi, hunk in enumerate(hunks):
            if hunk.kind == "removed":
                cls = ChangeClass.SECTION_MODIFIED
                title = f"Removed text in: {nw.title}"
            elif hunk.kind == "added":
                cls = ChangeClass.SECTION_MODIFIED
                title = f"Added text in: {nw.title}"
            else:
                cls = base_cls
                title = (
                    f"{'Meaning shift' if cls == ChangeClass.SEMANTIC_SHIFT else 'Text changed'} in: {nw.title}"
                )
            if multi:
                title = f"{title} ({hi + 1}/{len(hunks)})"

            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=cls,
                    impact=base_impact if hunk.kind == "changed" else ImpactHint.MEDIUM,
                    title=title,
                    description=f"Diff hunk in section «{nw.title}»",
                    before=hunk.before or None,
                    after=hunk.after or None,
                    section_old=e.old_id,
                    section_new=e.new_id,
                    source_stage="semantic",
                )
            )
            n += 1
    return changes


def llm_semantic_changes(
    old: DocumentMemory,
    new: DocumentMemory,
    alignment: list[AlignmentEntry],
    stage2: list[ChangeItem],
    client: LLMClient,
    *,
    start_id: int = 0,
    batch_pairs: int = 6,
) -> list[ChangeItem]:
    pairs = [
        e for e in alignment if e.match_type == "aligned" and e.old_id and e.new_id
    ]
    stage2_pairs = {(c.section_old, c.section_new) for c in stage2}
    todo = []
    for e in pairs:
        has_s2 = (e.old_id, e.new_id) in stage2_pairs or any(
            c.section_old == e.old_id or c.section_new == e.new_id for c in stage2
        )
        if should_skip_semantic(e.old_id, e.new_id, old, new, has_s2):
            continue
        todo.append(e)

    out: list[ChangeItem] = []
    n = start_id
    for i in range(0, len(todo), batch_pairs):
        batch = todo[i : i + batch_pairs]
        payload = {
            "stage2_changes": [
                {
                    "change_class": c.change_class.value,
                    "before": c.before,
                    "after": c.after,
                    "related_ids": c.related_ids,
                    "section_old": c.section_old,
                    "section_new": c.section_new,
                }
                for c in stage2
            ],
            "pairs": [
                {
                    "old": {
                        "section_id": e.old_id,
                        "title": old.sections[e.old_id].title,
                        "summary": old.sections[e.old_id].summary,
                        "body_text": old.sections[e.old_id].body_text,
                        "claims": [c.text for c in old.sections[e.old_id].key_claims],
                    },
                    "new": {
                        "section_id": e.new_id,
                        "title": new.sections[e.new_id].title,
                        "summary": new.sections[e.new_id].summary,
                        "body_text": new.sections[e.new_id].body_text,
                        "claims": [c.text for c in new.sections[e.new_id].key_claims],
                    },
                }
                for e in batch
            ],
        }
        messages = [
            ChatMessage(role="system", content=COMPARE_SYSTEM),
            ChatMessage(
                role="user",
                content="Compare pairs; return LLMCompareResult JSON.\n" + json.dumps(payload)[:45000],
            ),
        ]
        try:
            result = chat_json(client, messages, LLMCompareResult, max_tokens=4096)
        except (LLMError, Exception) as e:
            log.warning("semantic batch failed, falling back to heuristic: %s", e)
            out.extend(
                heuristic_semantic_changes(old, new, batch, stage2, start_id=n)
            )
            n = start_id + len(out)
            continue

        for ch in result.changes:
            try:
                cc = ChangeClass(ch.change_class)
            except ValueError:
                if ch.change_class in ("semantic_shift", "section_modified"):
                    cc = ChangeClass(ch.change_class)
                else:
                    continue
            if cc not in (
                ChangeClass.SEMANTIC_SHIFT,
                ChangeClass.SECTION_MODIFIED,
                ChangeClass.SECTION_RENAMED,
            ):
                # narrative-only attach for facts handled in merge
                if ch.relates_to_fact_key:
                    out.append(
                        ChangeItem(
                            change_id=f"ch_{n}",
                            change_class=ChangeClass.FACT_CHANGED,
                            impact=ch.impact,
                            title=ch.title,
                            description=ch.description,
                            why_it_matters=ch.why_it_matters,
                            before=ch.before,
                            after=ch.after,
                            section_old=ch.section_old,
                            section_new=ch.section_new,
                            related_ids=[f"key:{ch.relates_to_fact_key}"] if ch.relates_to_fact_key else [],
                            source_stage="semantic",
                        )
                    )
                    n += 1
                continue
            out.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=cc,
                    impact=ch.impact,
                    title=ch.title,
                    description=ch.description,
                    why_it_matters=ch.why_it_matters,
                    before=ch.before,
                    after=ch.after,
                    section_old=ch.section_old,
                    section_new=ch.section_new,
                    source_stage="semantic",
                )
            )
            n += 1
    return out
