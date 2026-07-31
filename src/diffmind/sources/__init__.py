"""Source adapters: path/URL → ExtractedDocument."""

from diffmind.sources.base import SourceError, UnsupportedSourceError, load_document
from diffmind.sources.router import discover_files, load_many

__all__ = [
    "SourceError",
    "UnsupportedSourceError",
    "discover_files",
    "load_document",
    "load_many",
]
