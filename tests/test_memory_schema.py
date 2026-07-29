from diffmind.models.memory import SCHEMA_VERSION, DocumentMemory, MemoryMeta, DocumentProfile
from datetime import datetime, timezone


def test_schema_version_constant():
    assert SCHEMA_VERSION == 1


def test_minimal_memory_roundtrip():
    mem = DocumentMemory(
        meta=MemoryMeta(
            memory_id="abc",
            created_at=datetime.now(timezone.utc),
            content_hash="0" * 64,
            doc_fingerprint="1" * 64,
            page_count=1,
        ),
        profile=DocumentProfile(title="T", human_summary="S"),
        outline=[],
        sections={},
        fact_ledger=[],
        entity_index=[],
    )
    data = mem.model_dump()
    mem2 = DocumentMemory.model_validate(data)
    assert mem2.meta.memory_id == "abc"
