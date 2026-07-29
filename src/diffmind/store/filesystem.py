from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from diffmind.models.memory import DocumentMemory
from diffmind.store import index as idx
from diffmind.store.migrate import migrate_memory
from diffmind.store.paths import memories_dir, memory_dir, memory_json_path


class MemoryStore:
    def __init__(self, home: Path) -> None:
        self.home = home.expanduser().resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        memories_dir(self.home).mkdir(exist_ok=True)
        idx.connect(self.home).close()

    def save(self, mem: DocumentMemory, *, source_pdf: Path | str | None = None) -> Path:
        mid = mem.meta.memory_id
        d = memory_dir(self.home, mid)
        d.mkdir(parents=True, exist_ok=True)

        # Keep a local copy of the PDF for visual diffs (source path may vanish)
        pdf_dest = d / "document.pdf"
        src = Path(source_pdf) if source_pdf else None
        if src is None and mem.meta.source_path:
            cand = Path(mem.meta.source_path)
            if cand.is_file():
                src = cand
        if src is not None and src.is_file():
            if not pdf_dest.is_file() or src.resolve() != pdf_dest.resolve():
                try:
                    shutil.copy2(src, pdf_dest)
                    mem.meta.source_path = str(pdf_dest)
                except OSError:
                    pass

        path = memory_json_path(self.home, mid)
        path.write_text(
            mem.model_dump_json(indent=2),
            encoding="utf-8",
        )
        idx.upsert_memory(self.home, mem)
        return path

    def pdf_path(self, memory_id: str) -> Path | None:
        """Return stored PDF for a memory, if present."""
        p = memory_dir(self.home, memory_id) / "document.pdf"
        if p.is_file():
            return p
        try:
            mem = self.load(memory_id)
        except (FileNotFoundError, ValueError):
            return None
        if mem.meta.source_path:
            sp = Path(mem.meta.source_path)
            if sp.is_file():
                return sp
        return None

    def load(self, memory_id: str) -> DocumentMemory:
        path = memory_json_path(self.home, memory_id)
        if not path.is_file():
            # try rebuild
            idx.rebuild_from_disk(self.home)
            if not path.is_file():
                raise FileNotFoundError(f"Unknown memory_id: {memory_id}")
        return load_memory_file(path)

    def delete(self, memory_id: str) -> None:
        d = memory_dir(self.home, memory_id)
        if d.is_dir():
            shutil.rmtree(d)
        idx.delete_memory(self.home, memory_id)

    def list(self) -> list[dict]:
        rows = idx.list_memories(self.home)
        if not rows:
            n = idx.rebuild_from_disk(self.home)
            if n:
                rows = idx.list_memories(self.home)
        return [dict(r) for r in rows]

    def find_by_content_hash(self, content_hash: str) -> DocumentMemory | None:
        mid = idx.find_by_content_hash(self.home, content_hash)
        if not mid:
            return None
        try:
            return self.load(mid)
        except FileNotFoundError:
            return None

    @staticmethod
    def new_memory_id() -> str:
        return uuid.uuid4().hex[:12]


def load_memory_file(path: Path) -> DocumentMemory:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Corrupt memory JSON: {path}") from e
    try:
        return migrate_memory(data)
    except Exception as e:
        raise ValueError(f"Invalid or unsupported memory schema: {path}: {e}") from e
