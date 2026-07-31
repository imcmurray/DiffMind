from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from diffmind import __version__
from diffmind.compare.pipeline import compare_memories
from diffmind.config import merge_settings
from diffmind.extract.pymupdf_extractor import EmptyPDFError
from diffmind.memory.builder import build_memory
from diffmind.store.filesystem import MemoryStore
from diffmind.views.compare_views import build_compare_views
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

    @app.get("/api/memories/{memory_id}/page/{page_num}")
    def memory_page_image(
        memory_id: str,
        page_num: int,
        zoom: float = 1.6,
        q: str | None = None,
        crop: str = "false",
        kind: str = "changed",
    ) -> Response:
        """Render one PDF page as PNG. Optional q= highlights matching text so the eye knows where to look.

        - q: snippet to search (before/after text); first few hits get a highlight box
        - crop=true: crop tightly around the first match (+ pad) instead of full page
        - kind: added|removed|changed → green/red/amber stroke
        """
        import hashlib

        import fitz

        if page_num < 1:
            raise HTTPException(400, "page_num must be >= 1")
        zoom = max(0.8, min(float(zoom), 2.5))
        do_crop = str(crop).lower() in ("1", "true", "yes", "on")
        q_clean = (q or "").strip()
        # Cap query so cache keys stay short; search uses progressive fallbacks
        q_key = q_clean[:180] if q_clean else ""
        kind = (kind or "changed").lower()
        if kind not in ("added", "removed", "changed"):
            kind = "changed"

        ms = MemoryStore(app.state.store_home)
        try:
            mem = ms.load(memory_id)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        pdf = ms.pdf_path(memory_id)
        if not pdf or not pdf.is_file():
            raise HTTPException(
                404,
                "No stored PDF for this memory — re-ingest the PDF so DiffMind keeps a local copy.",
            )

        cache_dir = app.state.store_home / "page_cache" / memory_id
        cache_dir.mkdir(parents=True, exist_ok=True)
        zkey = f"{zoom:.1f}".replace(".", "_")
        if q_key:
            qh = hashlib.sha1(f"{q_key}|{do_crop}|{kind}".encode()).hexdigest()[:12]
            cache_path = cache_dir / f"p{page_num}_z{zkey}_h{qh}.png"
        else:
            cache_path = cache_dir / f"p{page_num}_z{zkey}.png"
        if cache_path.is_file():
            return FileResponse(cache_path, media_type="image/png")

        colors = {
            "added": (0.15, 0.85, 0.45),
            "removed": (1.0, 0.25, 0.25),
            "changed": (1.0, 0.75, 0.12),
        }
        stroke = colors[kind]

        try:
            doc = fitz.open(pdf)
        except Exception as e:
            raise HTTPException(500, f"Failed to open PDF: {e}") from e
        try:
            if page_num > doc.page_count:
                raise HTTPException(
                    404, f"Page {page_num} out of range (doc has {doc.page_count} pages)"
                )
            page = doc[page_num - 1]
            hit_rects: list[fitz.Rect] = []
            if q_key:
                # Try longest useful fragments first (full → first line → token window)
                candidates = [q_key]
                first_line = q_key.split("\n")[0].strip()
                if first_line and first_line != q_key:
                    candidates.append(first_line)
                # Significant token windows (≥4 chars), join 3–6 tokens
                tokens = [t for t in __import__("re").findall(r"[A-Za-z0-9$%./:\-]+", q_key) if len(t) >= 3]
                for n in (6, 4, 3):
                    if len(tokens) >= n:
                        candidates.append(" ".join(tokens[:n]))
                        if len(tokens) > n + 2:
                            candidates.append(" ".join(tokens[2 : 2 + n]))
                seen_q: set[str] = set()
                for cand in candidates:
                    c = cand.strip()
                    if len(c) < 4 or c.casefold() in seen_q:
                        continue
                    seen_q.add(c.casefold())
                    try:
                        found = page.search_for(c, quads=False) or []
                    except Exception:
                        found = []
                    if found:
                        hit_rects = [fitz.Rect(r) for r in found[:6]]
                        break

            # Draw on a temp copy so we don't mutate cached pure pages incorrectly
            tmp = fitz.open()
            tmp_page = tmp.new_page(width=page.rect.width, height=page.rect.height)
            tmp_page.show_pdf_page(tmp_page.rect, doc, page_num - 1)
            if hit_rects:
                shape = tmp_page.new_shape()
                for r in hit_rects:
                    rr = fitz.Rect(r)
                    rr = rr + (-3, -2, 3, 2)
                    shape.draw_rect(rr)
                    shape.finish(
                        color=stroke,
                        fill=stroke,
                        fill_opacity=0.22,
                        width=2.2,
                        stroke_opacity=0.95,
                    )
                shape.commit()
                # Label so user knows what the box means
                top = min(r.y0 for r in hit_rects)
                label_rect = fitz.Rect(
                    page.rect.x0 + 8,
                    max(page.rect.y0 + 4, top - 16),
                    page.rect.x1 - 8,
                    max(page.rect.y0 + 18, top - 2),
                )
                try:
                    tmp_page.insert_textbox(
                        label_rect,
                        "LOOK HERE ↓  change is highlighted",
                        fontsize=9,
                        fontname="helv",
                        color=stroke,
                        align=fitz.TEXT_ALIGN_LEFT,
                    )
                except Exception:
                    pass

            clip = page.rect
            if do_crop and hit_rects:
                u = hit_rects[0]
                for r in hit_rects[1:]:
                    u |= r
                pad = 48
                clip = fitz.Rect(
                    max(page.rect.x0, u.x0 - pad),
                    max(page.rect.y0, u.y0 - pad * 1.2),
                    min(page.rect.x1, u.x1 + pad),
                    min(page.rect.y1, u.y1 + pad * 1.2),
                )
                # Keep a readable minimum height
                if clip.height < 80:
                    mid = (clip.y0 + clip.y1) / 2
                    clip.y0 = max(page.rect.y0, mid - 40)
                    clip.y1 = min(page.rect.y1, mid + 40)

            mat = fitz.Matrix(zoom, zoom)
            pix = tmp_page.get_pixmap(matrix=mat, clip=clip, alpha=False)
            pix.save(str(cache_path))
            tmp.close()
        finally:
            doc.close()

        _ = mem.meta.page_count
        return FileResponse(cache_path, media_type="image/png")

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
            "layers": getattr(result, "layers", None) or {},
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

    def _ingest_upload(upload: UploadFile, *, title: str | None, save: bool) -> tuple[Any, Path]:
        """Save upload to temp, build memory, optionally persist. Returns (mem, pdf_path)."""
        if not upload.filename or not upload.filename.lower().endswith(".pdf"):
            raise HTTPException(400, "Please upload a .pdf file")
        ms = MemoryStore(app.state.store_home)
        settings = app.state.settings
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            shutil.copyfileobj(upload.file, tmp)
        try:
            mem = build_memory(
                tmp_path,
                max_pages=settings.max_pages,
                max_file_mb=settings.max_file_mb,
                max_section_chars=settings.max_section_chars,
                no_llm=True,
            )
        except EmptyPDFError as e:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(422, f"Empty or scan-only PDF: {e}") from e
        if title:
            mem.profile.title = title
        if save:
            ms.save(mem, source_pdf=tmp_path)
            pdf = ms.pdf_path(mem.meta.memory_id) or tmp_path
            tmp_path.unlink(missing_ok=True)
            return mem, pdf
        return mem, tmp_path

    @app.post("/api/compare")
    async def compare(
        old_memory_id: str | None = Form(None),
        file: UploadFile | None = File(None),
        old_file: UploadFile | None = File(None),
        new_memory_id: str | None = Form(None),
        title: str | None = Form(None),
        title_old: str | None = Form(None),
        force: str = Form("true"),
        save_new: str = Form("true"),
        visual: str = Form("true"),
        visual_context: str = Form("true"),
    ) -> dict[str, Any]:
        """Compare two documents: memories and/or uploaded PDFs.

        Supported pairs:
          - old_memory_id + file (new PDF)
          - old_memory_id + new_memory_id
          - old_file + file  (two PDFs uploaded)
        """
        ms = MemoryStore(app.state.store_home)
        settings = app.state.settings
        force_b = str(force).lower() in ("1", "true", "yes", "on")
        save_b = str(save_new).lower() in ("1", "true", "yes", "on")
        do_visual = str(visual).lower() in ("1", "true", "yes", "on")
        do_ctx = str(visual_context).lower() in ("1", "true", "yes", "on")
        title_s = (title or "").strip() or None
        title_old_s = (title_old or "").strip() or None

        old_pdf: Path | None = None
        new_pdf: Path | None = None
        tmp_paths: list[Path] = []
        old_mid: str
        new_mid: str | None = None

        try:
            # --- old side ---
            if old_file and old_file.filename:
                old_mem, old_pdf = _ingest_upload(
                    old_file, title=title_old_s, save=True
                )
                old_mid = old_mem.meta.memory_id
            elif old_memory_id:
                try:
                    old_mem = ms.load(old_memory_id)
                except FileNotFoundError as e:
                    raise HTTPException(404, str(e)) from e
                except ValueError as e:
                    raise HTTPException(400, str(e)) from e
                old_mid = old_memory_id
                old_pdf = ms.pdf_path(old_memory_id)
            else:
                raise HTTPException(
                    400, "Provide old_memory_id or upload old_file (baseline PDF)"
                )

            # --- new side ---
            if new_memory_id:
                try:
                    new_mem = ms.load(new_memory_id)
                except FileNotFoundError as e:
                    raise HTTPException(404, str(e)) from e
                if title_s:
                    new_mem.profile.title = title_s
                    if save_b:
                        ms.save(new_mem)
                new_mid = new_memory_id
                new_pdf = ms.pdf_path(new_memory_id)
            elif file and file.filename:
                new_mem, new_pdf = _ingest_upload(file, title=title_s, save=save_b)
                new_mid = new_mem.meta.memory_id
                if not save_b:
                    tmp_paths.append(new_pdf)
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
            payload["old_memory_id"] = old_mid
            payload["new_memory_id"] = new_mid

            vis = None
            if do_visual:
                vis = _run_visual(old_pdf, new_pdf, include_context=do_ctx)
                if vis:
                    payload["visual"] = vis
                else:
                    payload["visual"] = {
                        "error": (
                            "Visual page crops unavailable — PDFs not stored with memories. "
                            "Re-ingest so DiffMind keeps local document.pdf copies."
                        )
                    }

            payload["views"] = build_compare_views(
                old_mem,
                new_mem,
                report,
                old_memory_id=old_mid,
                new_memory_id=new_mid,
                has_old_pdf=bool(old_pdf and old_pdf.is_file()),
                has_new_pdf=bool(new_pdf and new_pdf.is_file()),
                visual=vis if isinstance(vis, dict) and "error" not in vis else payload.get("visual"),
                align_min_score=settings.align_min_score,
            )
            return payload
        finally:
            for p in tmp_paths:
                p.unlink(missing_ok=True)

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
        payload["old_memory_id"] = old.meta.memory_id
        payload["new_memory_id"] = new.meta.memory_id
        payload["views"] = build_compare_views(
            old,
            new,
            report,
            old_memory_id=old.meta.memory_id,
            new_memory_id=new.meta.memory_id,
            has_old_pdf=True,
            has_new_pdf=True,
            visual=vis,
            align_min_score=settings.align_min_score,
        )
        return {
            "old_memory_id": old.meta.memory_id,
            "new_memory_id": new.meta.memory_id,
            "report": payload,
        }

    return app


app = create_app()
