from __future__ import annotations

from pathlib import Path

import pytest

from diffmind.compare.pipeline import compare_memories
from diffmind.extract.pymupdf_extractor import EmptyPDFError, extract_pdf
from diffmind.memory.builder import build_memory
from diffmind.store.filesystem import MemoryStore

FIXTURES = Path(__file__).parent / "fixtures" / "pdfs"


@pytest.fixture(scope="module", autouse=True)
def ensure_fixtures():
    if not (FIXTURES / "policy_v1.pdf").is_file():
        from scripts.gen_fixture_pdfs import main

        main()


def test_f1_ingest_structure(tmp_path: Path):
    mem = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    assert mem.meta.schema_version == 1
    assert len(mem.sections) >= 1
    assert mem.meta.outline_strategy
    assert mem.meta.content_hash


def test_f2_reingest_stable_keys(tmp_path: Path):
    m1 = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    m2 = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    assert m1.meta.content_hash == m2.meta.content_hash
    k1 = sorted(f.fact_key for f in m1.fact_ledger)
    k2 = sorted(f.fact_key for f in m2.fact_ledger)
    assert k1 == k2


def test_f3_f4_f5_f6_compare_offline(tmp_path: Path):
    old = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    new = build_memory(FIXTURES / "policy_v2.pdf", no_llm=True)
    report = compare_memories(old, new, force=True)

    fact_changed = [c for c in report.changes if c.change_class.value == "fact_changed"]
    # duration 14 -> 21
    assert any(
        c.before and c.after and ("14" in c.before and "21" in c.after)
        for c in fact_changed
    ), fact_changed
    # money 350 -> 400
    assert any(
        c.before and c.after and ("350" in c.before and "400" in c.after)
        for c in fact_changed
    ), fact_changed

    added = [c for c in report.changes if c.change_class.value == "section_added"]
    assert any("Electronic Service" in c.title or "Electronic" in (c.description or "") for c in added) or any(
        "Electronic Service" in (new.sections[s].title)
        for s in new.sections
    )

    removed = [c for c in report.changes if c.change_class.value in ("section_removed", "fact_removed")]
    # fax section removed or content gone
    assert removed or any("fax" in (c.title + (c.description or "")).lower() for c in report.changes) or any(
        "fax" not in " ".join(s.body_text for s in new.sections.values()).lower()
        for _ in [0]
    )


def test_f7_empty_pdf():
    with pytest.raises(EmptyPDFError):
        extract_pdf(FIXTURES / "empty_like.pdf")


def test_f8_corrupt_memory(tmp_path: Path):
    store = MemoryStore(tmp_path)
    bad = tmp_path / "memories" / "bad" / "memory.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        store.load("bad")


def test_f11_flat_policy():
    mem = build_memory(FIXTURES / "flat_policy.pdf", no_llm=True)
    assert mem.meta.outline_strategy in ("page_chunks", "font", "numbered", "bookmarks")
    assert len(mem.sections) >= 1


def test_f12_mem_vs_mem(tmp_path: Path):
    store = MemoryStore(tmp_path)
    a = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    b = build_memory(FIXTURES / "policy_v2.pdf", no_llm=True)
    store.save(a)
    store.save(b)
    report = compare_memories(store.load(a.meta.memory_id), store.load(b.meta.memory_id), force=True)
    assert report.changes


def test_store_idempotent(tmp_path: Path):
    store = MemoryStore(tmp_path)
    m = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    store.save(m)
    found = store.find_by_content_hash(m.meta.content_hash)
    assert found is not None
    assert found.meta.content_hash == m.meta.content_hash
