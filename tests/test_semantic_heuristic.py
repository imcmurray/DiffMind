from pathlib import Path

from diffmind.compare.pipeline import compare_memories
from diffmind.memory.builder import build_memory
from diffmind.memory.enrich import enrich_memory
from diffmind.llm.mock import MockLLMClient
from diffmind.models.llm_io import LLMMemoryFragment, LLMSectionOut, LLMClaimOut

FIXTURES = Path(__file__).parent / "fixtures" / "pdfs"


def test_compare_includes_heuristic_or_facts():
    old = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    new = build_memory(FIXTURES / "policy_v2.pdf", no_llm=True)
    report = compare_memories(old, new, force=True, llm_client=None)
    assert report.changes
    assert any(c.change_class.value == "fact_changed" for c in report.changes)
    assert report.executive_summary
    assert report.narrative_sections


def test_mock_enrich():
    mem = build_memory(FIXTURES / "policy_v1.pdf", no_llm=True)
    client = MockLLMClient(
        responder=lambda msgs: LLMMemoryFragment(
            document_level=None,
            sections=[
                LLMSectionOut(
                    section_id=list(mem.sections.keys())[0],
                    summary="Mock summary of purpose section.",
                    key_claims=[
                        LLMClaimOut(text="Filing is governed by this policy.", polarity="asserts")
                    ],
                )
            ],
        ).model_dump_json()
    )
    out = enrich_memory(mem, client)
    assert out.meta.enrich_mode == "llm"
    first = list(out.sections.values())[0]
    assert first.summary.startswith("Mock") or "Mock" in first.summary or first.key_claims
