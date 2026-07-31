from __future__ import annotations

from pathlib import Path

from diffmind.models.extracted import ExtractedDocument


class SourceError(Exception):
    """Failed to load or extract a source document."""


class UnsupportedSourceError(SourceError):
    """File type is not supported by any adapter."""


def load_document(
    path: str | Path,
    *,
    max_pages: int = 100,
    max_file_mb: float = 50.0,
) -> ExtractedDocument:
    """Load a local file into ExtractedDocument via the matching adapter."""
    from diffmind.sources.docx_source import load_docx
    from diffmind.sources.pdf import load_pdf
    from diffmind.sources.text_source import load_text

    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise SourceError(f"Not a file: {p}")

    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return load_pdf(p, max_pages=max_pages, max_file_mb=max_file_mb)
    if suffix in {".docx"}:
        return load_docx(p, max_file_mb=max_file_mb)
    if suffix in {".txt", ".md", ".markdown", ".rst"}:
        return load_text(p, max_file_mb=max_file_mb)
    raise UnsupportedSourceError(
        f"Unsupported file type '{suffix}' for {p.name} "
        f"(supported: .pdf, .docx, .txt, .md)"
    )
