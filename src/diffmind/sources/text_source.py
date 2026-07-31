from __future__ import annotations

from pathlib import Path

from diffmind.models.extracted import ExtractedBlock, ExtractedDocument
from diffmind.sources.base import SourceError


def load_text(path: str | Path, *, max_file_mb: float = 50.0) -> ExtractedDocument:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise SourceError(f"Not a file: {path}")

    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > max_file_mb:
        raise SourceError(f"File exceeds max size {max_file_mb} MB ({size_mb:.1f} MB)")

    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = path.read_text(encoding="latin-1")
    except Exception as e:
        raise SourceError(f"Failed to read {path.name}: {e}") from e

    full_text = raw.strip()
    if len(full_text) < 20:
        raise SourceError(f"No extractable text in {path.name}")

    blocks: list[ExtractedBlock] = []
    for para in full_text.split("\n\n"):
        t = para.strip()
        if t:
            blocks.append(ExtractedBlock(text=t, page=1, font_size=11.0))

    return ExtractedDocument(
        source_path=str(path),
        source_name=path.name,
        page_count=1,
        metadata_title=None,
        blocks=blocks,
        tables=[],
        full_text=full_text,
        bookmarks=[],
    )
