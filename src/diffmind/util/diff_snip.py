"""Extract compact before/after snippets — only the parts that actually differ."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


@dataclass
class DiffHunk:
    before: str
    after: str
    kind: str  # changed | removed | added


def _lines(text: str) -> list[str]:
    if not text:
        return []
    # Normalize newlines; keep non-empty-ish lines for comparison
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _trim_pair(a: str, b: str, max_chars: int = 360) -> tuple[str, str]:
    a = a.strip()
    b = b.strip()
    if len(a) > max_chars:
        a = a[: max_chars - 1].rstrip() + "…"
    if len(b) > max_chars:
        b = b[: max_chars - 1].rstrip() + "…"
    return a, b


def _inline_focus(old_line: str, new_line: str, pad: int = 40) -> tuple[str, str]:
    """If two lines mostly match, return only the differing spans with a little context."""
    if not old_line and not new_line:
        return "", ""
    if not old_line or not new_line:
        return old_line, new_line
    if old_line == new_line:
        return "", ""

    sm = difflib.SequenceMatcher(None, old_line, new_line, autojunk=False)
    # Find first and last differing character ranges
    opcodes = [op for op in sm.get_opcodes() if op[0] != "equal"]
    if not opcodes:
        return old_line, new_line

    o0 = min(op[1] for op in opcodes)
    o1 = max(op[2] for op in opcodes)
    n0 = min(op[3] for op in opcodes)
    n1 = max(op[4] for op in opcodes)

    # Expand context
    o0 = max(0, o0 - pad)
    o1 = min(len(old_line), o1 + pad)
    n0 = max(0, n0 - pad)
    n1 = min(len(new_line), n1 + pad)

    left = old_line[o0:o1]
    right = new_line[n0:n1]
    if o0 > 0:
        left = "…" + left
    if o1 < len(old_line):
        left = left + "…"
    if n0 > 0:
        right = "…" + right
    if n1 < len(new_line):
        right = right + "…"
    return left, right


def compact_text_diff(
    old: str,
    new: str,
    *,
    max_hunks: int = 12,
    max_chars_per_side: int = 400,
    context_lines: int = 0,
) -> list[DiffHunk]:
    """
    Return only differing hunks between old and new text.

    Skips identical lines/blocks so the UI can show real changes, not whole sections.
    """
    a = _lines(old or "")
    b = _lines(new or "")
    if not a and not b:
        return []
    if a == b:
        return []

    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    hunks: list[DiffHunk] = []

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if len(hunks) >= max_hunks:
            break

        # optional tiny context (usually 0 — user wants only changes)
        ci1 = max(0, i1 - context_lines)
        ci2 = min(len(a), i2 + context_lines)
        cj1 = max(0, j1 - context_lines)
        cj2 = min(len(b), j2 + context_lines)

        old_block = "\n".join(a[ci1:ci2]).strip()
        new_block = "\n".join(b[cj1:cj2]).strip()

        if tag == "replace":
            # Single-line replace → focus on character-level delta
            if (i2 - i1) == 1 and (j2 - j1) == 1:
                left, right = _inline_focus(a[i1], b[j1])
                old_block, new_block = left, right
            kind = "changed"
        elif tag == "delete":
            kind = "removed"
            new_block = ""
        else:  # insert
            kind = "added"
            old_block = ""

        old_block, new_block = _trim_pair(old_block, new_block, max_chars_per_side)
        if not old_block and not new_block:
            continue
        hunks.append(DiffHunk(before=old_block, after=new_block, kind=kind))

    # Fallback: if line-diff found nothing useful but texts differ (whitespace-ish)
    if not hunks and (old or "").strip() != (new or "").strip():
        left, right = _inline_focus(
            re.sub(r"\s+", " ", (old or "").strip()),
            re.sub(r"\s+", " ", (new or "").strip()),
            pad=60,
        )
        left, right = _trim_pair(left or (old or "")[:200], right or (new or "")[:200])
        hunks.append(DiffHunk(before=left, after=right, kind="changed"))

    return hunks


def compact_side_by_side(old: str, new: str, **kwargs) -> tuple[str, str]:
    """Merge all hunks into a single before/after pair for one ChangeItem."""
    hunks = compact_text_diff(old, new, **kwargs)
    if not hunks:
        return "", ""
    if len(hunks) == 1:
        return hunks[0].before, hunks[0].after
    befores = []
    afters = []
    for i, h in enumerate(hunks, 1):
        if h.before:
            befores.append(f"[{i}] {h.before}" if len(hunks) > 1 else h.before)
        if h.after:
            afters.append(f"[{i}] {h.after}" if len(hunks) > 1 else h.after)
    return "\n".join(befores), "\n".join(afters)
