from __future__ import annotations

from diffmind.compare.align import AlignmentEntry
from diffmind.memory.fact_identity import anchor_from_fact_key
from diffmind.models.delta import ChangeClass, ChangeItem
from diffmind.models.memory import DocumentMemory, Fact, ImpactHint
from diffmind.util.similarity import token_set_ratio


def _facts_by_section(mem: DocumentMemory) -> dict[str, list[Fact]]:
    out: dict[str, list[Fact]] = {}
    for f in mem.fact_ledger:
        out.setdefault(f.section_id, []).append(f)
    return out


def diff_facts(
    old: DocumentMemory,
    new: DocumentMemory,
    alignment: list[AlignmentEntry],
    *,
    start_id: int = 0,
) -> list[ChangeItem]:
    changes: list[ChangeItem] = []
    n = start_id
    old_by = _facts_by_section(old)
    new_by = _facts_by_section(new)

    matched_old_ids: set[str] = set()
    matched_new_ids: set[str] = set()

    for entry in alignment:
        if entry.match_type != "aligned" or not entry.old_id or not entry.new_id:
            continue
        ofacts = old_by.get(entry.old_id, [])
        nfacts = new_by.get(entry.new_id, [])
        pair_changes, mo, mn = _diff_pair(ofacts, nfacts, entry.old_id, entry.new_id, n)
        n += len(pair_changes)
        changes.extend(pair_changes)
        matched_old_ids |= mo
        matched_new_ids |= mn

    # fact_moved: same fact_key different sections
    old_key_map = {f.fact_key: f for f in old.fact_ledger if f.fact_id not in matched_old_ids}
    new_key_map = {f.fact_key: f for f in new.fact_ledger if f.fact_id not in matched_new_ids}
    for key, of in list(old_key_map.items()):
        nf = new_key_map.get(key)
        if nf and of.section_id != nf.section_id:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.FACT_MOVED,
                    impact=ImpactHint.LOW,
                    title=f"Fact moved: {of.label}",
                    description=f"Same value moved sections ({of.section_id} → {nf.section_id})",
                    before=of.value_raw,
                    after=nf.value_raw,
                    section_old=of.section_id,
                    section_new=nf.section_id,
                    fact_type=of.fact_type,
                    related_ids=[of.fact_id, nf.fact_id, f"key:{of.fact_key}"],
                    source_stage="fact",
                )
            )
            n += 1
            matched_old_ids.add(of.fact_id)
            matched_new_ids.add(nf.fact_id)

    return changes


def _diff_pair(
    ofacts: list[Fact],
    nfacts: list[Fact],
    old_sid: str,
    new_sid: str,
    start_n: int,
) -> tuple[list[ChangeItem], set[str], set[str]]:
    changes: list[ChangeItem] = []
    n = start_n
    matched_o: set[str] = set()
    matched_n: set[str] = set()

    # exact key match → unchanged
    new_by_key = {f.fact_key: f for f in nfacts}
    for of in ofacts:
        nf = new_by_key.get(of.fact_key)
        if nf:
            matched_o.add(of.fact_id)
            matched_n.add(nf.fact_id)

    # value-change via anchor_key
    def anchors(facts: list[Fact], exclude: set[str]) -> dict[str, list[Fact]]:
        d: dict[str, list[Fact]] = {}
        for f in facts:
            if f.fact_id in exclude:
                continue
            ak = anchor_from_fact_key(f.fact_key)
            if ak:
                d.setdefault(ak, []).append(f)
        return d

    oa = anchors(ofacts, matched_o)
    na = anchors(nfacts, matched_n)
    for ak, olist in oa.items():
        nlist = na.get(ak, [])
        if len(olist) == 1 and len(nlist) == 1:
            of, nf = olist[0], nlist[0]
            ov = of.value_normalized or of.value_raw
            nv = nf.value_normalized or nf.value_raw
            if ov != nv:
                impact = of.impact_hint if of.impact_hint != ImpactHint.UNKNOWN else ImpactHint.HIGH
                changes.append(
                    ChangeItem(
                        change_id=f"ch_{n}",
                        change_class=ChangeClass.FACT_CHANGED,
                        impact=impact,
                        title=f"Changed {of.fact_type.value}: {of.label}",
                        description=f"{of.value_raw} → {nf.value_raw}",
                        before=of.value_raw,
                        after=nf.value_raw,
                        section_old=old_sid,
                        section_new=new_sid,
                        fact_type=of.fact_type,
                        related_ids=[
                            of.fact_id,
                            nf.fact_id,
                            f"key:{of.fact_key}",
                            f"key:{nf.fact_key}",
                        ],
                        source_stage="fact",
                    )
                )
                n += 1
                matched_o.add(of.fact_id)
                matched_n.add(nf.fact_id)

    # fuzzy rescue
    rest_o = [f for f in ofacts if f.fact_id not in matched_o]
    rest_n = [f for f in nfacts if f.fact_id not in matched_n]
    used_n: set[str] = set()
    for of in rest_o:
        best = None
        best_score = 0.0
        for nf in rest_n:
            if nf.fact_id in used_n or nf.fact_type != of.fact_type:
                continue
            ctx_s = token_set_ratio(of.context_snippet or "", nf.context_snippet or "")
            lab_s = token_set_ratio(of.label, nf.label)
            score = 0.6 * ctx_s + 0.4 * lab_s
            if score > best_score:
                best_score = score
                best = nf
        if best and best_score >= 0.72:
            ov = of.value_normalized or of.value_raw
            nv = best.value_normalized or best.value_raw
            if ov != nv:
                changes.append(
                    ChangeItem(
                        change_id=f"ch_{n}",
                        change_class=ChangeClass.FACT_CHANGED,
                        impact=ImpactHint.HIGH,
                        title=f"Changed {of.fact_type.value}: {of.label}",
                        description=f"{of.value_raw} → {best.value_raw}",
                        before=of.value_raw,
                        after=best.value_raw,
                        section_old=old_sid,
                        section_new=new_sid,
                        fact_type=of.fact_type,
                        related_ids=[
                            of.fact_id,
                            best.fact_id,
                            f"key:{of.fact_key}",
                            f"key:{best.fact_key}",
                        ],
                        source_stage="fact",
                    )
                )
                n += 1
            matched_o.add(of.fact_id)
            matched_n.add(best.fact_id)
            used_n.add(best.fact_id)

    for of in ofacts:
        if of.fact_id not in matched_o:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.FACT_REMOVED,
                    impact=of.impact_hint if of.impact_hint != ImpactHint.UNKNOWN else ImpactHint.MEDIUM,
                    title=f"Removed {of.fact_type.value}: {of.label}",
                    description=of.value_raw,
                    before=of.value_raw,
                    section_old=old_sid,
                    fact_type=of.fact_type,
                    related_ids=[of.fact_id, f"key:{of.fact_key}"],
                    source_stage="fact",
                )
            )
            n += 1
            matched_o.add(of.fact_id)

    for nf in nfacts:
        if nf.fact_id not in matched_n:
            changes.append(
                ChangeItem(
                    change_id=f"ch_{n}",
                    change_class=ChangeClass.FACT_ADDED,
                    impact=nf.impact_hint if nf.impact_hint != ImpactHint.UNKNOWN else ImpactHint.MEDIUM,
                    title=f"Added {nf.fact_type.value}: {nf.label}",
                    description=nf.value_raw,
                    after=nf.value_raw,
                    section_new=new_sid,
                    fact_type=nf.fact_type,
                    related_ids=[nf.fact_id, f"key:{nf.fact_key}"],
                    source_stage="fact",
                )
            )
            n += 1
            matched_n.add(nf.fact_id)

    return changes, matched_o, matched_n
