from __future__ import annotations

from pathlib import Path

from diffmind.extract.pymupdf_extractor import EmptyPDFError, extract_pdf
from diffmind.models.extracted import ExtractedDocument
from diffmind.sources.base import SourceError


def load_pdf(
    path: str | Path,
    *,
    max_pages: int = 100,
    max_file_mb: float = 50.0,
) -> ExtractedDocument:
    try:
        return extract_pdf(path, max_pages=max_pages, max_file_mb=max_file_mb)
    except EmptyPDFError as e:
        raise SourceError(str(e)) from e
    except FileNotFoundError as e:
        raise SourceError(str(e)) from e
    except ValueError as e:
        raise SourceError(str(e)) from e
