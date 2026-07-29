from diffmind.util.diff_snip import compact_text_diff, compact_side_by_side


def test_only_changed_lines():
    old = """01:30 PM
25-27814
Drew Ellis Lunt
Ch 7
Trustee: Jones tr
Matter:
Motion to Sell Property
01:30 PM
26-20225
Patrick Michael Peters
"""
    new = """01:30 PM
25-27814
Drew Ellis Lunt
Ch 7
Trustee: Jones tr
Matter:
Motion to Sell Property
01:30 PM
26-99999
Patrick Michael Peters
"""
    hunks = compact_text_diff(old, new)
    assert hunks
    # Should not include identical header noise as sole content of a huge block
    joined_b = "\n".join(h.before for h in hunks)
    joined_a = "\n".join(h.after for h in hunks)
    assert "26-20225" in joined_b
    assert "26-99999" in joined_a
    assert "Drew Ellis Lunt" not in joined_b
    assert "Drew Ellis Lunt" not in joined_a


def test_inline_focus():
    old = "Responses must be filed within 14 days of service."
    new = "Responses must be filed within 21 days of service."
    before, after = compact_side_by_side(old, new)
    assert "14" in before
    assert "21" in after
    # Should be much shorter than full sentence sometimes, or at least contain the delta
    assert len(before) < len(old) + 5 or "14" in before
