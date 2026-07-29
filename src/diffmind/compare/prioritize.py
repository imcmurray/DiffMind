from __future__ import annotations

from diffmind.models.delta import ChangeItem
from diffmind.models.memory import ImpactHint

_ORDER = {
    ImpactHint.CRITICAL: 0,
    ImpactHint.HIGH: 1,
    ImpactHint.MEDIUM: 2,
    ImpactHint.LOW: 3,
    ImpactHint.UNKNOWN: 4,
}


def prioritize(changes: list[ChangeItem]) -> list[ChangeItem]:
    return sorted(changes, key=lambda c: (_ORDER.get(c.impact, 9), c.change_class.value, c.title))
