from __future__ import annotations

from dataclasses import dataclass

from diffmind.models.memory import DocumentMemory, SectionMemory
from diffmind.util.similarity import token_set_ratio
from diffmind.util.text import collapse_ws


@dataclass
class AlignmentEntry:
    old_id: str | None
    new_id: str | None
    score: float
    match_type: str  # aligned | added | removed


def _ordered_sections(mem: DocumentMemory) -> list[SectionMemory]:
    return sorted(mem.sections.values(), key=lambda s: s.order_index)


def _parent_chain(mem: DocumentMemory, sec: SectionMemory) -> str:
    parts = [sec.title]
    # flat outline in M1 — parent_id often None
    return " / ".join(parts)


def pair_score(old: SectionMemory, new: SectionMemory, mem_old: DocumentMemory, mem_new: DocumentMemory) -> float:
    title_sim = token_set_ratio(collapse_ws(old.title), collapse_ws(new.title))
    path_sim = token_set_ratio(_parent_chain(mem_old, old), _parent_chain(mem_new, new))
    preview_sim = token_set_ratio(old.text_preview[:300], new.text_preview[:300])
    return 0.55 * title_sim + 0.25 * path_sim + 0.20 * preview_sim


def align_sections(
    old: DocumentMemory,
    new: DocumentMemory,
    *,
    min_score: float = 0.55,
    gap_penalty: float = 0.35,
) -> list[AlignmentEntry]:
    """Needleman–Wunsch order-preserving alignment."""
    A = _ordered_sections(old)
    B = _ordered_sections(new)
    n, m = len(A), len(B)
    if n == 0 and m == 0:
        return []
    if n == 0:
        return [AlignmentEntry(None, s.section_id, 0.0, "added") for s in B]
    if m == 0:
        return [AlignmentEntry(s.section_id, None, 0.0, "removed") for s in A]

    # DP score matrix
    NEG = -1e9
    S = [[0.0] * (m + 1) for _ in range(n + 1)]
    ptr = [[""] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        S[i][0] = -gap_penalty * i
        ptr[i][0] = "U"
    for j in range(1, m + 1):
        S[0][j] = -gap_penalty * j
        ptr[0][j] = "L"

    scores = [[0.0] * m for _ in range(n)]
    for i in range(n):
        for j in range(m):
            scores[i][j] = pair_score(A[i], B[j], old, new)

    for i in range(1, n + 1):
        for j in range(1, m + 1):
            ps = scores[i - 1][j - 1]
            diag = S[i - 1][j - 1] + (ps if ps >= min_score else NEG)
            up = S[i - 1][j] - gap_penalty
            left = S[i][j - 1] - gap_penalty
            best = max(diag, up, left)
            S[i][j] = best
            if best == diag:
                ptr[i][j] = "D"
            elif best == up:
                ptr[i][j] = "U"
            else:
                ptr[i][j] = "L"

    # traceback
    i, j = n, m
    rev: list[AlignmentEntry] = []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ptr[i][j] == "D":
            ps = scores[i - 1][j - 1]
            if ps >= min_score:
                rev.append(AlignmentEntry(A[i - 1].section_id, B[j - 1].section_id, ps, "aligned"))
            else:
                rev.append(AlignmentEntry(A[i - 1].section_id, None, 0.0, "removed"))
                rev.append(AlignmentEntry(None, B[j - 1].section_id, 0.0, "added"))
            i -= 1
            j -= 1
        elif i > 0 and (j == 0 or ptr[i][j] == "U"):
            rev.append(AlignmentEntry(A[i - 1].section_id, None, 0.0, "removed"))
            i -= 1
        else:
            rev.append(AlignmentEntry(None, B[j - 1].section_id, 0.0, "added"))
            j -= 1

    rev.reverse()
    return rev
