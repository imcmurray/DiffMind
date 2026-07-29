from datetime import datetime, timezone

from diffmind.compare.align import align_sections
from diffmind.models.memory import (
    DocumentMemory,
    DocumentProfile,
    MemoryMeta,
    SectionMemory,
)


def _sec(sid: str, title: str, order: int, body: str = "body") -> SectionMemory:
    return SectionMemory(
        section_id=sid,
        title=title,
        level=1,
        order_index=order,
        summary=body[:50],
        text_digest=body,
        text_preview=body[:500],
        text_char_count=len(body),
        body_text=body,
    )


def _mem(sections: list[SectionMemory]) -> DocumentMemory:
    return DocumentMemory(
        meta=MemoryMeta(
            memory_id="x",
            created_at=datetime.now(timezone.utc),
            content_hash="a" * 64,
            doc_fingerprint="b" * 64,
            page_count=1,
        ),
        profile=DocumentProfile(title="T", human_summary="S"),
        outline=[],
        sections={s.section_id: s for s in sections},
        fact_ledger=[],
        entity_index=[],
    )


def test_align_identical():
    s = [_sec("s0", "Deadlines", 0, "14 days"), _sec("s1", "Fees", 1, "$350")]
    old, new = _mem(s), _mem(s)
    al = align_sections(old, new)
    aligned = [e for e in al if e.match_type == "aligned"]
    assert len(aligned) == 2
