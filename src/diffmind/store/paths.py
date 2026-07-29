from __future__ import annotations

from pathlib import Path


def memories_dir(home: Path) -> Path:
    return home / "memories"


def memory_dir(home: Path, memory_id: str) -> Path:
    return memories_dir(home) / memory_id


def memory_json_path(home: Path, memory_id: str) -> Path:
    return memory_dir(home, memory_id) / "memory.json"


def index_db_path(home: Path) -> Path:
    return home / "index.sqlite"


def session_llm_dir(home: Path) -> Path:
    return home / "session_llm"
