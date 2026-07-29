from __future__ import annotations

from diffmind.models.memory import SCHEMA_VERSION, DocumentMemory


def migrate_memory(data: dict) -> DocumentMemory:
    """Load memory JSON, applying schema migrations if needed."""
    version = int(data.get("meta", {}).get("schema_version", 0) or 0)
    if version == 0:
        # try top-level
        version = int(data.get("schema_version", SCHEMA_VERSION) or SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported memory schema_version={version}; expected {SCHEMA_VERSION}"
        )
    return DocumentMemory.model_validate(data)
