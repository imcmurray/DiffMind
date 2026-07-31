from __future__ import annotations

from pathlib import Path

from diffmind.models.extracted import ExtractedDocument
from diffmind.sources.base import SourceError, UnsupportedSourceError, load_document

SUPPORTED_SUFFIXES = {".pdf", ".docx", ".txt", ".md", ".markdown", ".rst"}


def discover_files(
    paths: list[str | Path],
    *,
    recursive: bool = True,
) -> list[Path]:
    """Expand files and directories into a sorted list of supported documents."""
    found: list[Path] = []
    seen: set[Path] = set()

    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if p.is_file():
            if p.suffix.lower() in SUPPORTED_SUFFIXES and p not in seen:
                found.append(p)
                seen.add(p)
            continue
        if p.is_dir():
            globber = p.rglob if recursive else p.glob
            for child in sorted(globber("*")):
                if (
                    child.is_file()
                    and child.suffix.lower() in SUPPORTED_SUFFIXES
                    and child not in seen
                ):
                    found.append(child)
                    seen.add(child)
            continue
        raise SourceError(f"Path not found: {p}")

    return found


def load_many(
    paths: list[str | Path],
    *,
    recursive: bool = True,
    max_pages: int = 100,
    max_file_mb: float = 50.0,
) -> tuple[list[ExtractedDocument], list[tuple[str, str]]]:
    """
    Load many sources.

    Returns (successful ExtractedDocuments, list of (path, error) failures).
    """
    files = discover_files(paths, recursive=recursive)
    ok: list[ExtractedDocument] = []
    failed: list[tuple[str, str]] = []
    for f in files:
        try:
            ok.append(load_document(f, max_pages=max_pages, max_file_mb=max_file_mb))
        except (SourceError, UnsupportedSourceError) as e:
            failed.append((str(f), str(e)))
        except Exception as e:
            failed.append((str(f), f"{type(e).__name__}: {e}"))
    return ok, failed
