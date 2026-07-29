from __future__ import annotations

import sqlite3
from pathlib import Path

from diffmind.models.memory import DocumentMemory
from diffmind.store.paths import index_db_path, memories_dir, memory_json_path


def connect(home: Path) -> sqlite3.Connection:
    home.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(index_db_path(home)))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memories (
          memory_id       TEXT PRIMARY KEY,
          doc_fingerprint TEXT NOT NULL,
          content_hash    TEXT NOT NULL,
          source_path     TEXT,
          source_name     TEXT,
          title           TEXT,
          page_count      INTEGER,
          schema_version  INTEGER NOT NULL,
          created_at      TEXT NOT NULL,
          labels          TEXT,
          memory_path     TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memories_fingerprint ON memories(doc_fingerprint)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memories_content_hash ON memories(content_hash)"
    )
    conn.commit()
    return conn


def upsert_memory(home: Path, mem: DocumentMemory) -> None:
    conn = connect(home)
    try:
        path = str(memory_json_path(home, mem.meta.memory_id))
        conn.execute(
            """
            INSERT INTO memories (
              memory_id, doc_fingerprint, content_hash, source_path, source_name,
              title, page_count, schema_version, created_at, labels, memory_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(memory_id) DO UPDATE SET
              doc_fingerprint=excluded.doc_fingerprint,
              content_hash=excluded.content_hash,
              source_path=excluded.source_path,
              source_name=excluded.source_name,
              title=excluded.title,
              page_count=excluded.page_count,
              schema_version=excluded.schema_version,
              created_at=excluded.created_at,
              memory_path=excluded.memory_path
            """,
            (
                mem.meta.memory_id,
                mem.meta.doc_fingerprint,
                mem.meta.content_hash,
                mem.meta.source_path,
                mem.meta.source_name,
                mem.profile.title,
                mem.meta.page_count,
                mem.meta.schema_version,
                mem.meta.created_at.isoformat(),
                None,
                path,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def delete_memory(home: Path, memory_id: str) -> None:
    conn = connect(home)
    try:
        conn.execute("DELETE FROM memories WHERE memory_id = ?", (memory_id,))
        conn.commit()
    finally:
        conn.close()


def list_memories(home: Path) -> list[sqlite3.Row]:
    conn = connect(home)
    try:
        rows = conn.execute(
            "SELECT * FROM memories ORDER BY created_at DESC"
        ).fetchall()
        return list(rows)
    finally:
        conn.close()


def find_by_content_hash(home: Path, content_hash: str) -> str | None:
    conn = connect(home)
    try:
        row = conn.execute(
            "SELECT memory_id FROM memories WHERE content_hash = ? LIMIT 1",
            (content_hash,),
        ).fetchone()
        return row["memory_id"] if row else None
    finally:
        conn.close()


def rebuild_from_disk(home: Path) -> int:
    """Rescan memories/*/memory.json into SQLite. Returns count."""
    from diffmind.store.filesystem import load_memory_file

    mdir = memories_dir(home)
    if not mdir.is_dir():
        return 0
    count = 0
    for child in mdir.iterdir():
        if not child.is_dir():
            continue
        path = child / "memory.json"
        if not path.is_file():
            continue
        try:
            mem = load_memory_file(path)
            upsert_memory(home, mem)
            count += 1
        except Exception:
            continue
    return count
