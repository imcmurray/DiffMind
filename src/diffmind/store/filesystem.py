from __future__ import annotations

import json
import logging
import os
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from diffmind.models.memory import DocumentMemory
from diffmind.store import index as idx
from diffmind.store.migrate import migrate_memory
from diffmind.store.paths import memories_dir, memory_dir, memory_json_path

log = logging.getLogger(__name__)


def _replace_file(dest: Path, write: Callable[[BinaryIO, Path], None]) -> None:
    """Fill a temporary file beside dest, flush it to disk, then swap it in."""
    tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "xb") as f:
            write(f, tmp)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _copy_file(src: Path, dest: Path) -> None:
    """Copy src (content and metadata) over dest by way of _replace_file."""
    # Opening a pipe would block, so refuse it up front (as shutil.copy2 does)
    if src.is_fifo():
        raise shutil.SpecialFileError(f"{src} is a named pipe")

    def write(out: BinaryIO, tmp: Path) -> None:
        with open(src, "rb") as source:
            shutil.copyfileobj(source, out)
        # Flush first so a later write cannot reset the copied modification time
        out.flush()
        shutil.copystat(src, tmp)

    _replace_file(dest, write)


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
        previous_source_path = mem.meta.source_path
        try:
            src = Path(source_pdf) if source_pdf else None
            if src is None and mem.meta.source_path:
                cand = Path(mem.meta.source_path)
                if cand.is_file():
                    src = cand
            if src is not None:
                stored = src.is_file() and pdf_dest.is_file()
                if not (stored and src.resolve() == pdf_dest.resolve()):
                    _copy_file(src, pdf_dest)
                mem.meta.source_path = str(pdf_dest)
        except OSError as e:
            mem.meta.source_path = str(pdf_dest) if pdf_dest.is_file() else None
            # Class name only: the message and traceback can carry file names
            log.warning("Could not copy the PDF for memory %s: %s", mid, type(e).__name__)

        path = memory_json_path(self.home, mid)
        try:
            data = mem.model_dump_json(indent=2).encode("utf-8")
            _replace_file(path, lambda out, _tmp: out.write(data))
        except BaseException:
            mem.meta.source_path = previous_source_path
            raise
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
