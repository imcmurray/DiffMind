from __future__ import annotations

import hashlib
import re


_WS = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    return _WS.sub(" ", text or "").strip().casefold()


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def content_hash(normalized_full_text: str) -> str:
    return sha256_hex(normalize_text(normalized_full_text))


def context_fingerprint(context_window: str) -> str:
    return sha256_hex(normalize_text(context_window))[:12]


def text_digest(body_text: str) -> str:
    return sha256_hex(normalize_text(body_text))
