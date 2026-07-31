from __future__ import annotations

import re


_WS = re.compile(r"\s+")


def collapse_ws(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def first_sentences(text: str, n: int = 2, max_chars: int = 1200) -> str:
    text = collapse_ws(text)
    if not text:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = " ".join(parts[:n]).strip()
    if len(out) > max_chars:
        return out[: max_chars - 1].rstrip() + "…"
    return out


def humanize_filename(stem: str) -> str:
    s = re.sub(r"[_\-]+", " ", stem)
    s = re.sub(r"\s+", " ", s).strip()
    return s.title() if s else "Untitled"


def context_window(text: str, start: int, end: int, pad: int = 48) -> str:
    """Chars before + after the span (value itself excluded) so anchors survive value edits."""
    lo = max(0, start - pad)
    hi = min(len(text), end + pad)
    before = text[lo:start]
    after = text[end:hi]
    return collapse_ws(before + " " + after)


def with_section_heading(
    title: str | None,
    body: str | None,
    *,
    max_chars: int = 1200,
) -> str:
    """Title + body for section evidence (heading is part of the change, not just body).

    Avoids double-prepending when the body already starts with the heading.
    """
    title = (title or "").strip()
    body = (body or "").strip()
    if not title and not body:
        return ""
    if not title:
        text = body
    elif not body:
        text = title
    elif body.casefold().startswith(title.casefold()):
        text = body
    elif body.split("\n", 1)[0].strip().casefold() == title.casefold():
        text = body
    else:
        text = f"{title}\n{body}"
    if len(text) > max_chars:
        return text[: max_chars - 1].rstrip() + "…"
    return text
