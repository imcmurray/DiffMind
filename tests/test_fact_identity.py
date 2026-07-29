from diffmind.memory.fact_harvest import harvest_section
from diffmind.memory.fact_identity import anchor_from_fact_key


def test_duration_and_money_keys_stable():
    body = "Responses must be filed within 14 days of service. The fee is $350."
    c1 = harvest_section("s0", body)
    c2 = harvest_section("s0", body)
    keys1 = sorted(c.fact_key for c in c1)
    keys2 = sorted(c.fact_key for c in c2)
    assert keys1 == keys2
    types = {c.fact_type.value for c in c1}
    assert "duration" in types
    assert "money" in types


def test_value_change_changes_key_keeps_anchor():
    b1 = "filed within 14 days of service"
    b2 = "filed within 21 days of service"
    c1 = harvest_section("s0", b1)
    c2 = harvest_section("s0", b2)
    d1 = [c for c in c1 if c.fact_type.value == "duration"]
    d2 = [c for c in c2 if c.fact_type.value == "duration"]
    assert d1 and d2
    assert d1[0].fact_key != d2[0].fact_key
    a1 = anchor_from_fact_key(d1[0].fact_key)
    a2 = anchor_from_fact_key(d2[0].fact_key)
    assert a1 == a2
