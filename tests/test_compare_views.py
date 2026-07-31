from pathlib import Path

from diffmind.compare.pipeline import compare_memories
from diffmind.memory.builder import build_memory
from diffmind.views.compare_views import build_compare_views

FIXTURES = Path(__file__).parent / "fixtures" / "pdfs"


def test_review_modes_on_policy_demo():
    v1 = FIXTURES / "policy_v1.pdf"
    v2 = FIXTURES / "policy_v2.pdf"
    if not v1.is_file():
        from scripts.gen_fixture_pdfs import main

        main()
    old = build_memory(v1, no_llm=True)
    new = build_memory(v2, no_llm=True)
    report = compare_memories(old, new, force=True, llm_client=None)
    views = build_compare_views(
        old,
        new,
        report,
        old_memory_id=old.meta.memory_id,
        new_memory_id=new.meta.memory_id,
        has_old_pdf=True,
        has_new_pdf=True,
    )
    # Primary review modes
    assert "brief" in views
    assert "tour" in views
    assert "sameless" in views
    assert "evidence" in views
    assert "lenses" in views

    brief = views["brief"]
    assert brief["bottom_line"]
    assert "material" in brief and "cosmetic" in brief
    assert brief["counts"]["total"] >= 1
    assert all("claim" in it for it in brief["material"] + brief["cosmetic"])

    tour = views["tour"]
    assert tour["total"] == len(tour["steps"])
    assert tour["total"] >= 1
    assert tour["steps"][0]["step"] == 1
    assert "headline" in tour["steps"][0]

    sameless = views["sameless"]
    assert sameless["blocks"]
    assert any(b.get("type") == "delta" for b in sameless["blocks"])
    assert sameless["counts"]["deltas"] >= 1

    ev = views["evidence"]
    assert ev["has_old_pdf"] is True
    assert ev["old_memory_id"]

    # Legacy still present for compat
    assert views["change_list"]["counts"]["total"] >= 1
    assert views["outline_map"]["nodes"]
    assert views["dual_reader"]["anchor_count"] >= 0
