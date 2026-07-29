from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from diffmind import __version__
from diffmind.compare.pipeline import compare_memories
from diffmind.config import merge_settings
from diffmind.extract.pymupdf_extractor import EmptyPDFError
from diffmind.memory.builder import build_memory
from diffmind.store.filesystem import MemoryStore
from diffmind.visual.pdf_visual_diff import build_visual_diff

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(store: Path | None = None) -> FastAPI:
    import os

    # Prefer explicit store, then DIFFMIND_HOME from `diffmind serve`
    if store is None and os.environ.get("DIFFMIND_HOME"):
        store = Path(os.environ["DIFFMIND_HOME"])
    settings = merge_settings(store=store)
    settings.ensure_home()
    home = settings.resolved_home()

    app = FastAPI(title="DiffMind", version=__version__)
    app.state.store_home = home
    app.state.settings = settings

    visual_root = home / "visual"
    visual_root.mkdir(exist_ok=True)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.mount("/visual", StaticFiles(directory=str(visual_root)), name="visual")

    @app.get("/", response_class=HTMLResponse)
    def index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            return HTMLResponse("<h1>DiffMind</h1><p>UI assets missing.</p>", status_code=500)
        return FileResponse(index_path)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        ms = MemoryStore(app.state.store_home)
        return {
            "ok": True,
            "version": __version__,
            "store": str(app.state.store_home),
            "memory_count": len(ms.list()),
        }

    @app.get("/api/memories")
    def list_memories() -> list[dict[str, Any]]:
        ms = MemoryStore(app.state.store_home)
        return ms.list()

    @app.get("/api/memories/{memory_id}")
    def show_memory(memory_id: str) -> dict[str, Any]:
        ms = MemoryStore(app.state.store_home)
        try:
            mem = ms.load(memory_id)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {
            "memory_id": mem.meta.memory_id,
            "title": mem.profile.title,
            "summary": mem.profile.human_summary,
            "page_count": mem.meta.page_count,
            "sections": len(mem.sections),
            "facts": len(mem.fact_ledger),
            "outline_strategy": mem.meta.outline_strategy,
            "enrich_mode": mem.meta.enrich_mode,
            "content_hash": mem.meta.content_hash,
            "created_at": mem.meta.created_at.isoformat(),
            "outline": [
                {
                    "id": s.section_id,
                    "title": s.title,
                    "chars": s.text_char_count,
                    "facts": len(s.fact_ids),
                }
                for s in sorted(mem.sections.values(), key=lambda x: x.order_index)
            ],
        }

    @app.delete("/api/memories/{memory_id}")
    def delete_memory(memory_id: str) -> dict[str, str]:
        ms = MemoryStore(app.state.store_home)
        ms.delete(memory_id)
        return {"status": "deleted", "memory_id": memory_id}

    @app.post("/api/ingest")
    async def ingest(
        file: UploadFile = File(...),
        title: str | None = Form(None),
        force_new: str = Form("false"),
    ) -> dict[str, Any]:
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise HTTPException(400, "Please upload a .pdf file")
        force = str(force_new).lower() in ("1", "true", "yes", "on")
        ms = MemoryStore(app.state.store_home)
        settings = app.state.settings
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            shutil.copyfileobj(file.file, tmp)
        try:
            try:
                mem = build_memory(
                    tmp_path,
                    max_pages=settings.max_pages,
                    max_file_mb=settings.max_file_mb,
                    max_section_chars=settings.max_section_chars,
                    no_llm=True,
                )
            except EmptyPDFError as e:
                raise HTTPException(422, f"Empty or scan-only PDF: {e}") from e
            except Exception as e:
                raise HTTPException(400, f"Ingest failed: {e}") from e

            if title:
                mem.profile.title = title

            if not force:
                existing = ms.find_by_content_hash(mem.meta.content_hash)
                if existing:
                    return {
                        "memory_id": existing.meta.memory_id,
                        "title": existing.profile.title,
                        "sections": len(existing.sections),
                        "facts": len(existing.fact_ledger),
                        "outline_strategy": existing.meta.outline_strategy,
                        "deduped": True,
                    }

            ms.save(mem, source_pdf=tmp_path)
            return {
                "memory_id": mem.meta.memory_id,
                "title": mem.profile.title,
                "sections": len(mem.sections),
                "facts": len(mem.fact_ledger),
                "outline_strategy": mem.meta.outline_strategy,
                "deduped": False,
            }
        finally:
            tmp_path.unlink(missing_ok=True)

    def _run_visual(
        old_pdf: Path | None,
        new_pdf: Path | None,
        *,
        include_context: bool = True,
    ) -> dict[str, Any] | None:
        if not old_pdf or not new_pdf or not old_pdf.is_file() or not new_pdf.is_file():
            return None
        compare_id = uuid.uuid4().hex[:12]
        out_dir = visual_root / compare_id
        try:
            result = build_visual_diff(
                old_pdf,
                new_pdf,
                out_dir,
                include_context=include_context,
                max_pages=min(50, settings.max_pages),
            )
        except Exception as e:
            return {"error": str(e), "compare_id": compare_id}
        return {
            "compare_id": result.compare_id,
            "summary": result.summary,
            "stats": result.entry_stats,
            "scenes": [
                {
                    **sc,
                    "old_url": (
                        f"/visual/{compare_id}/{sc['old_url']}" if sc.get("old_url") else None
                    ),
                    "new_url": (
                        f"/visual/{compare_id}/{sc['new_url']}" if sc.get("new_url") else None
                    ),
                }
                for sc in (result.scenes or [])
            ],
            "pages": [
                {
                    "page": p.page,
                    "side": p.side,
                    "url": f"/visual/{compare_id}/{Path(p.path).name}",
                    "kind_counts": p.kind_counts,
                    "crop": p.crop,
                    "labels": p.labels,
                    "scene_id": p.scene_id,
                    "scene_kind": p.scene_kind,
                    "callout": p.callout,
                }
                for p in result.pages
            ],
        }

    @app.post("/api/compare")
    async def compare(
        old_memory_id: str = Form(...),
        file: UploadFile | None = File(None),
        new_memory_id: str | None = Form(None),
        title: str | None = Form(None),
        force: str = Form("true"),
        save_new: str = Form("true"),
        visual: str = Form("true"),
        visual_context: str = Form("true"),
    ) -> dict[str, Any]:
        ms = MemoryStore(app.state.store_home)
        settings = app.state.settings
        force_b = str(force).lower() in ("1", "true", "yes", "on")
        save_b = str(save_new).lower() in ("1", "true", "yes", "on")
        do_visual = str(visual).lower() in ("1", "true", "yes", "on")
        do_ctx = str(visual_context).lower() in ("1", "true", "yes", "on")
        title_s = (title or "").strip() or None
        try:
            old_mem = ms.load(old_memory_id)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

        old_pdf = ms.pdf_path(old_memory_id)
        new_pdf: Path | None = None
        tmp_new: Path | None = None

        try:
            if new_memory_id:
                try:
                    new_mem = ms.load(new_memory_id)
                except FileNotFoundError as e:
                    raise HTTPException(404, str(e)) from e
                if title_s:
                    new_mem.profile.title = title_s
                    if save_b:
                        ms.save(new_mem)
                new_pdf = ms.pdf_path(new_memory_id)
            elif file and file.filename:
                if not file.filename.lower().endswith(".pdf"):
                    raise HTTPException(400, "Please upload a .pdf file")
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                    tmp_new = Path(tmp.name)
                    shutil.copyfileobj(file.file, tmp)
                try:
                    new_mem = build_memory(
                        tmp_new,
                        max_pages=settings.max_pages,
                        max_file_mb=settings.max_file_mb,
                        max_section_chars=settings.max_section_chars,
                        no_llm=True,
                    )
                except EmptyPDFError as e:
                    raise HTTPException(422, f"Empty or scan-only PDF: {e}") from e
                if title_s:
                    new_mem.profile.title = title_s
                if save_b:
                    ms.save(new_mem, source_pdf=tmp_new)
                    new_pdf = ms.pdf_path(new_mem.meta.memory_id) or tmp_new
                else:
                    new_pdf = tmp_new
            else:
                raise HTTPException(400, "Provide a new PDF file or new_memory_id")

            report = compare_memories(
                old_mem,
                new_mem,
                align_min_score=settings.align_min_score,
                identity_warn_threshold=settings.identity_warn_threshold,
                force=force_b,
                llm_client=None,
            )
            payload = report.model_dump(mode="json")

            if do_visual:
                vis = _run_visual(old_pdf, new_pdf, include_context=do_ctx)
                if vis:
                    payload["visual"] = vis
                else:
                    payload["visual"] = {
                        "error": (
                            "Visual diff unavailable — old PDF not stored with memory. "
                            "Re-ingest the old calendar so DiffMind keeps a local copy."
                        )
                    }
            return payload
        finally:
            if tmp_new is not None:
                tmp_new.unlink(missing_ok=True)

    def _fixture_dir() -> Path:
        candidates = [
            Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "pdfs",
            Path.cwd() / "tests" / "fixtures" / "pdfs",
        ]
        for c in candidates:
            if (c / "policy_v1.pdf").is_file():
                return c
        return candidates[0]

    @app.post("/api/demo")
    def run_demo() -> dict[str, Any]:
        """Run built-in policy v1→v2 demo and return the report."""
        fixtures = _fixture_dir()
        v1, v2 = fixtures / "policy_v1.pdf", fixtures / "policy_v2.pdf"
        if not v1.is_file():
            raise HTTPException(500, "Demo fixtures missing. Run: uv run python scripts/gen_fixture_pdfs.py")

        ms = MemoryStore(app.state.store_home)
        settings = app.state.settings
        old = build_memory(v1, max_section_chars=settings.max_section_chars, no_llm=True)
        ms.save(old, source_pdf=v1)
        new = build_memory(v2, max_section_chars=settings.max_section_chars, no_llm=True)
        ms.save(new, source_pdf=v2)
        report = compare_memories(old, new, force=True, llm_client=None)
        payload = report.model_dump(mode="json")
        vis = _run_visual(v1, v2, include_context=True)
        if vis:
            payload["visual"] = vis
        return {
            "old_memory_id": old.meta.memory_id,
            "new_memory_id": new.meta.memory_id,
            "report": payload,
        }

    return app


app = create_app()
