"""Atomic MemoryStore.save() and reporting of failed PDF copies.

All content here is invented.
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from diffmind.models.memory import (
    DocumentMemory,
    DocumentProfile,
    MemoryMeta,
    SectionMemory,
)
from diffmind.store import filesystem, index
from diffmind.store.filesystem import MemoryStore

LOGGER = "diffmind.store.filesystem"
MEM_ID = "mem-garden-0001"
TITLE = "Garden Club Notes"
NEW_TITLE = "Garden Club Minutes Revised"
SECTION_TEXT = "Tulip bulbs are shared at the autumn meeting."
SECRET = "zz-exception-message-zz"
PDF_ONE = b"%PDF-1.4 sample one"
PDF_TWO = b"%PDF-1.4 sample two, a bit longer"


def make_memory(source_path: str | None = None, title: str = TITLE) -> DocumentMemory:
    return DocumentMemory(
        meta=MemoryMeta(
            memory_id=MEM_ID,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            source_path=source_path,
            content_hash="a" * 64,
            doc_fingerprint="b" * 64,
            page_count=1,
        ),
        profile=DocumentProfile(title=title, human_summary="A short note."),
        outline=[],
        sections={
            "s1": SectionMemory(
                section_id="s1",
                title="Bulbs",
                level=1,
                order_index=0,
                summary="Bulb sharing.",
                text_digest="d" * 64,
                text_preview=SECTION_TEXT,
                body_text=SECTION_TEXT,
            )
        },
        fact_ledger=[],
        entity_index=[],
    )


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def sources(tmp_path: Path) -> Path:
    d = tmp_path / "sources"
    d.mkdir()
    return d


def source(sources: Path, name: str = "club-source.pdf", data: bytes = PDF_ONE) -> Path:
    p = sources / name
    p.write_bytes(data)
    return p


def mdir(home: Path) -> Path:
    return home / "memories" / MEM_ID


def files_in(home: Path) -> set[str]:
    return {p.name for p in mdir(home).iterdir()}


def load(home: Path) -> DocumentMemory:
    return MemoryStore(home).load(MEM_ID)


def index_row(home: Path) -> dict:
    rows = [dict(r) for r in MemoryStore(home).list() if r["memory_id"] == MEM_ID]
    assert len(rows) == 1
    return rows[0]


def store_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == LOGGER and r.levelno >= logging.WARNING]


def fail_replace_for(mp: pytest.MonkeyPatch, name: str, exc: BaseException) -> None:
    real = os.replace

    def fake(src, dst, *a, **kw):
        if Path(dst).name == name:
            raise exc
        return real(src, dst, *a, **kw)

    mp.setattr("diffmind.store.filesystem.os.replace", fake)


def raiser(exc: BaseException):
    def fake(*a, **kw):
        raise exc

    return fake


def partial_copy(exc: BaseException):
    def fake(fsrc, fdst, *a, **kw):
        fdst.write(fsrc.read(5))
        fdst.flush()
        raise exc

    return fake


def assert_safe_warning(caplog, error_name: str, *forbidden: str) -> None:
    records = store_warnings(caplog)
    assert len(records) == 1, [r.getMessage() for r in records]
    rec = records[0]
    assert rec.levelno == logging.WARNING
    assert not rec.exc_info
    assert not rec.exc_text
    assert not rec.stack_info
    text = logging.Formatter().format(rec)
    assert MEM_ID in text
    assert error_name in text
    for bad in (SECRET, TITLE, NEW_TITLE, SECTION_TEXT, *forbidden):
        assert bad not in text


# --- criterion 1 ---------------------------------------------------------


def test_c1_roundtrip(home, sources, caplog):
    src = source(sources)
    mem = make_memory(source_path=str(src))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        out = MemoryStore(home).save(mem, source_pdf=src)
    stored = mdir(home) / "document.pdf"
    assert out == mdir(home) / "memory.json"
    assert load(home) == mem
    assert stored.read_bytes() == PDF_ONE
    assert load(home).meta.source_path == str(stored)
    assert index_row(home)["source_path"] == str(stored)
    assert src.read_bytes() == PDF_ONE
    assert store_warnings(caplog) == []
    assert files_in(home) == {"memory.json", "document.pdf"}  # criterion 12


def test_c1_implicit_source_and_str_argument(home, sources):
    src = source(sources)
    MemoryStore(home).save(make_memory(source_path=str(src)))
    assert (mdir(home) / "document.pdf").read_bytes() == PDF_ONE
    MemoryStore(home).save(make_memory(), source_pdf=str(source(sources, "b.pdf", PDF_TWO)))
    assert (mdir(home) / "document.pdf").read_bytes() == PDF_TWO


def test_json_content_is_indented_utf8(home):
    mem = make_memory(title="Jardín — notes")
    out = MemoryStore(home).save(mem)
    assert out.read_bytes() == mem.model_dump_json(indent=2).encode("utf-8")


# --- criteria 2, 3, 4 ----------------------------------------------------


@pytest.mark.parametrize("failing", ["replace", "fsync"])
def test_c2_c3_c4_json_failure_keeps_old(home, sources, monkeypatch, failing):
    src = source(sources)
    MemoryStore(home).save(make_memory(), source_pdf=src)
    json_path = mdir(home) / "memory.json"
    before = json_path.read_bytes()

    elsewhere = str(sources / "gone.pdf")
    mem = make_memory(source_path=elsewhere, title=NEW_TITLE)
    err = OSError(SECRET)
    upserts = []
    with monkeypatch.context() as mp:
        mp.setattr(index, "upsert_memory", lambda *a: upserts.append(a))
        if failing == "replace":
            fail_replace_for(mp, "memory.json", err)
        else:
            mp.setattr("diffmind.store.filesystem.os.fsync", raiser(err))
        with pytest.raises(OSError) as info:
            MemoryStore(home).save(mem)
    assert info.value is err
    assert upserts == []  # criterion 11
    assert json_path.read_bytes() == before
    assert load(home).profile.title == TITLE
    assert index_row(home)["title"] == TITLE
    assert mem.meta.source_path == elsewhere  # criterion 4
    assert files_in(home) == {"memory.json", "document.pdf"}


def test_c4_source_path_restored_after_copy_then_json_failure(home, sources, monkeypatch):
    src = source(sources)
    mem = make_memory(source_path=str(src))
    with monkeypatch.context() as mp:
        fail_replace_for(mp, "memory.json", OSError(SECRET))
        with pytest.raises(OSError):
            MemoryStore(home).save(mem, source_pdf=src)
    assert mem.meta.source_path == str(src)
    assert "memory.json" not in files_in(home)
    assert files_in(home) <= {"document.pdf"}
    # retry succeeds
    MemoryStore(home).save(mem, source_pdf=src)
    assert load(home).meta.source_path == str(mdir(home) / "document.pdf")


@pytest.mark.parametrize("exc_type", [KeyboardInterrupt, RuntimeError])
def test_non_oserror_json_failure_cleans_up(home, monkeypatch, exc_type):
    MemoryStore(home).save(make_memory())
    before = (mdir(home) / "memory.json").read_bytes()
    mem = make_memory(source_path="/nowhere/x.pdf", title=NEW_TITLE)
    with monkeypatch.context() as mp:
        mp.setattr("diffmind.store.filesystem.os.fsync", raiser(exc_type(SECRET)))
        with pytest.raises(exc_type):
            MemoryStore(home).save(mem)
    assert (mdir(home) / "memory.json").read_bytes() == before
    assert mem.meta.source_path == "/nowhere/x.pdf"
    assert files_in(home) == {"memory.json"}


def test_cleanup_error_does_not_hide_original(home, monkeypatch):
    original = OSError("original")

    def bad_unlink(*a, **kw):
        raise PermissionError("cleanup")

    with monkeypatch.context() as mp:
        mp.setattr("diffmind.store.filesystem.os.replace", raiser(original))
        mp.setattr(Path, "unlink", bad_unlink)
        mp.setattr(os, "unlink", bad_unlink)
        mp.setattr(os, "remove", bad_unlink)
        with pytest.raises(OSError) as info:
            MemoryStore(home).save(make_memory())
    assert info.value is original


# --- criteria 5, 6, 7 ----------------------------------------------------


def inject_pdf_failure(mp: pytest.MonkeyPatch, step: str, err: BaseException) -> None:
    if step == "copyfileobj":
        mp.setattr("diffmind.store.filesystem.shutil.copyfileobj", partial_copy(err))
    elif step == "copystat":
        mp.setattr("diffmind.store.filesystem.shutil.copystat", raiser(err))
    elif step == "replace":
        fail_replace_for(mp, "document.pdf", err)
    elif step == "fsync":
        real = os.fsync
        calls = []

        def first_fails(fd):
            calls.append(fd)
            if len(calls) == 1:  # the PDF is written before the JSON
                raise err
            return real(fd)

        mp.setattr("diffmind.store.filesystem.os.fsync", first_fails)
    elif step == "open":
        real_open = open

        def fake_open(file, mode="r", *a, **kw):
            if "club-new" in str(file):
                raise err
            return real_open(file, mode, *a, **kw)

        mp.setattr("builtins.open", fake_open)
        mp.setattr("io.open", fake_open)


STEPS = ["copyfileobj", "copystat", "fsync", "replace", "open"]


@pytest.mark.parametrize("step", STEPS)
def test_c5_c7_failed_copy_keeps_old_pdf(home, sources, monkeypatch, caplog, step):
    MemoryStore(home).save(make_memory(), source_pdf=source(sources))
    new_src = source(sources, "club-new.pdf", PDF_TWO)
    mem = make_memory(source_path=str(new_src), title=NEW_TITLE)
    stored = mdir(home) / "document.pdf"

    with caplog.at_level(logging.WARNING, logger=LOGGER), monkeypatch.context() as mp:
        inject_pdf_failure(mp, step, PermissionError(SECRET))
        out = MemoryStore(home).save(mem, source_pdf=new_src)

    assert out == mdir(home) / "memory.json"
    assert stored.read_bytes() == PDF_ONE
    loaded = load(home)
    assert loaded.profile.title == NEW_TITLE
    assert loaded.meta.source_path == str(stored)
    assert mem.meta.source_path == str(stored)
    assert index_row(home)["title"] == NEW_TITLE
    assert index_row(home)["source_path"] == str(stored)
    assert_safe_warning(caplog, "PermissionError", "club-new", str(sources))
    assert files_in(home) == {"memory.json", "document.pdf"}


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("explicit", [True, False])
def test_c6_c7_failed_copy_without_old_pdf(home, sources, monkeypatch, caplog, step, explicit):
    src = source(sources, "club-new.pdf")
    mem = make_memory(source_path=str(src))
    with caplog.at_level(logging.WARNING, logger=LOGGER), monkeypatch.context() as mp:
        inject_pdf_failure(mp, step, OSError(SECRET))
        MemoryStore(home).save(mem, source_pdf=src if explicit else None)

    assert load(home).meta.source_path is None
    assert mem.meta.source_path is None
    assert index_row(home)["source_path"] is None
    assert not (mdir(home) / "document.pdf").exists()
    assert MemoryStore(home).pdf_path(MEM_ID) is None
    assert_safe_warning(caplog, "OSError", "club-new", str(sources))
    assert files_in(home) == {"memory.json"}


@pytest.mark.parametrize("exc_type", [RuntimeError, KeyboardInterrupt])
def test_non_oserror_copy_failure_propagates(home, sources, monkeypatch, caplog, exc_type):
    MemoryStore(home).save(make_memory(), source_pdf=source(sources))
    before = (mdir(home) / "memory.json").read_bytes()
    new_src = source(sources, "club-new.pdf", PDF_TWO)
    with monkeypatch.context() as mp:
        inject_pdf_failure(mp, "copyfileobj", exc_type(SECRET))
        with pytest.raises(exc_type):
            MemoryStore(home).save(make_memory(title=NEW_TITLE), source_pdf=new_src)
    assert (mdir(home) / "memory.json").read_bytes() == before
    assert (mdir(home) / "document.pdf").read_bytes() == PDF_ONE
    assert files_in(home) == {"memory.json", "document.pdf"}
    assert store_warnings(caplog) == []


# --- criterion 8 ---------------------------------------------------------


def test_c8_missing_explicit_source(home, sources, caplog):
    missing = sources / "club-missing.pdf"
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        MemoryStore(home).save(make_memory(), source_pdf=missing)
    assert load(home).meta.source_path is None
    assert_safe_warning(caplog, "FileNotFoundError", "club-missing", str(sources))
    assert files_in(home) == {"memory.json"}


def test_missing_explicit_source_does_not_fall_back(home, sources, caplog):
    """source_pdf given: always use it, even if source_path is a good file."""
    good = source(sources)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        MemoryStore(home).save(
            make_memory(source_path=str(good)), source_pdf=sources / "nope.pdf"
        )
    assert not (mdir(home) / "document.pdf").exists()
    assert load(home).meta.source_path is None
    assert len(store_warnings(caplog)) == 1


@pytest.mark.parametrize("kind", ["directory", "long_name"])
def test_unusable_explicit_source_is_failed_copy(home, sources, caplog, kind):
    bad = sources if kind == "directory" else sources / ("n" * 400)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        MemoryStore(home).save(make_memory(), source_pdf=bad)
    assert load(home).meta.source_path is None
    assert len(store_warnings(caplog)) == 1
    assert files_in(home) == {"memory.json"}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_named_pipe_source_does_not_block(home, sources, caplog):
    fifo = sources / "pipe.pdf"
    os.mkfifo(fifo)
    errors: list[BaseException] = []

    def run():
        try:
            MemoryStore(home).save(make_memory(), source_pdf=fifo)
        except BaseException as e:  # pragma: no cover - reported below
            errors.append(e)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(30)
    assert not t.is_alive()
    assert errors == []
    assert load(home).meta.source_path is None
    assert len(store_warnings(caplog)) == 1


# --- criteria 9, 10 ------------------------------------------------------


@pytest.mark.parametrize("via", ["direct", "symlink", "implicit"])
@pytest.mark.parametrize("pointed_elsewhere", [True, False])
def test_c9_source_is_stored_pdf(home, sources, monkeypatch, caplog, via, pointed_elsewhere):
    if via == "implicit" and pointed_elsewhere:
        pytest.skip("implicit source is source_path itself")
    MemoryStore(home).save(make_memory(), source_pdf=source(sources))
    stored = mdir(home) / "document.pdf"
    before = stored.stat()
    arg: Path | None = stored
    if via == "symlink":
        arg = sources / "link.pdf"
        arg.symlink_to(stored)
    current = str(sources / "other.pdf") if pointed_elsewhere else str(stored)
    if via == "implicit":
        arg = None
    mem = make_memory(source_path=current)
    copies = []
    with caplog.at_level(logging.WARNING, logger=LOGGER), monkeypatch.context() as mp:
        mp.setattr(
            "diffmind.store.filesystem.shutil.copyfileobj", lambda *a, **k: copies.append(a)
        )
        MemoryStore(home).save(mem, source_pdf=arg)
    after = stored.stat()
    assert copies == []
    assert stored.read_bytes() == PDF_ONE
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert load(home).meta.source_path == str(stored)
    assert store_warnings(caplog) == []
    assert files_in(home) == {"memory.json", "document.pdf"}


@pytest.mark.parametrize("gone", [True, False])
def test_c10_implicit_source_missing_or_unset(home, sources, caplog, gone):
    path = str(sources / "vanished.pdf") if gone else None
    mem = make_memory(source_path=path)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        MemoryStore(home).save(mem)
    assert mem.meta.source_path == path
    assert load(home).meta.source_path == path
    assert store_warnings(caplog) == []
    assert files_in(home) == {"memory.json"}


# --- criterion 11 / edge 13 ----------------------------------------------


def test_c11_json_in_place_when_index_called(home, monkeypatch):
    MemoryStore(home).save(make_memory())
    seen = []
    real = index.upsert_memory

    def spy(h, mem):
        seen.append((mdir(home) / "memory.json").read_bytes())
        real(h, mem)

    mem = make_memory(title=NEW_TITLE)
    monkeypatch.setattr(index, "upsert_memory", spy)
    MemoryStore(home).save(mem)
    assert seen == [mem.model_dump_json(indent=2).encode("utf-8")]


def test_index_failure_propagates_and_json_stays(home, monkeypatch):
    MemoryStore(home).save(make_memory())
    with monkeypatch.context() as mp:
        mp.setattr(index, "upsert_memory", raiser(RuntimeError("index down")))
        with pytest.raises(RuntimeError, match="index down"):
            MemoryStore(home).save(make_memory(title=NEW_TITLE))
    assert load(home).profile.title == NEW_TITLE
    assert files_in(home) == {"memory.json"}


# --- temporary files, ordering, metadata ---------------------------------


def test_each_file_is_fsynced_complete_then_replaced(home, sources, monkeypatch):
    events: list[tuple] = []
    copies = []
    real_fsync, real_replace, real_copy = os.fsync, os.replace, shutil.copyfileobj

    def fsync(fd):
        st = os.fstat(fd)
        events.append(("fsync", st.st_ino, st.st_size))
        real_fsync(fd)

    def replace(a, b):
        st = os.stat(a)
        events.append(("replace", st.st_ino, st.st_size, Path(a), Path(b)))
        real_replace(a, b)

    def copy(*a, **kw):
        copies.append(a)
        return real_copy(*a, **kw)

    src = source(sources)
    with monkeypatch.context() as mp:
        mp.setattr("diffmind.store.filesystem.os.fsync", fsync)
        mp.setattr("diffmind.store.filesystem.os.replace", replace)
        mp.setattr("diffmind.store.filesystem.shutil.copyfileobj", copy)
        for _ in range(2):
            MemoryStore(home).save(make_memory(), source_pdf=src)

    assert [e[0] for e in events] == ["fsync", "replace"] * 4
    for synced, replaced in zip(events[::2], events[1::2]):
        assert synced[1:3] == replaced[1:3]  # same file, already complete
    replaces = events[1::2]
    assert [e[4].name for e in replaces] == ["document.pdf", "memory.json"] * 2
    tmps = [e[3] for e in replaces]
    assert len({t.name for t in tmps}) == 4
    for t in tmps:
        assert t.parent == mdir(home)
        assert t.name not in ("memory.json", "document.pdf")
    assert len(copies) == 2  # PDF content only


def test_interleaved_save_uses_its_own_temp_file(home, monkeypatch):
    """A second save that runs while the first is mid-swap must not collide."""
    real = os.replace
    nested = []

    def replace(a, b):
        if not nested:
            nested.append(True)
            MemoryStore(home).save(make_memory(title=NEW_TITLE))
        real(a, b)

    with monkeypatch.context() as mp:
        mp.setattr("diffmind.store.filesystem.os.replace", replace)
        MemoryStore(home).save(make_memory())
    assert load(home).profile.title == TITLE  # last replace wins
    assert files_in(home) == {"memory.json"}


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_file_permissions_and_pdf_metadata(home, sources):
    src = source(sources)
    src.chmod(0o600)
    os.utime(src, (1_600_000_000, 1_600_000_000))
    old = os.umask(0o022)
    try:
        MemoryStore(home).save(make_memory(), source_pdf=src)
    finally:
        os.umask(old)
    pdf = (mdir(home) / "document.pdf").stat()
    assert stat.S_IMODE(pdf.st_mode) == 0o600
    assert int(pdf.st_mtime) == 1_600_000_000
    assert stat.S_IMODE((mdir(home) / "memory.json").stat().st_mode) == 0o644
