"""Servidor FastAPI y API REST 100% local para PurgaLocal Studio."""

from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import hashlib
import io
import json
from pathlib import Path
import threading
import time
import uuid
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from humanizer_local import __version__
from humanizer_local.config import STATIC_DIR, settings
from humanizer_local.core.aidetect_client import check_aidetect_status, scan_text_neural
from humanizer_local.core.exporters import (
    build_clean_docx_from_text,
    convert_docx_bytes_to_clean_pdf,
    detect_pdf_export_engine,
)
from humanizer_local.core.ollama_client import check_ollama_status
from humanizer_local.core.pipeline import process_file_full, process_text_full
from humanizer_local.core.readiness import evaluate_academic_readiness
from humanizer_local.core.report_exporter import build_report_html_bytes, build_report_json_bytes
from humanizer_local.core.rules_loader import get_rules_inventory
from humanizer_local.core.stylometry import analyze_text
from humanizer_local.core.text_engine import EngineOptions
from humanizer_local.core.unicode_forensics import audit_unicode_only
from humanizer_local.mcp_server import build_mcp_http_app

_mcp_holder: dict[str, Any] = {"app": build_mcp_http_app()}


async def _mcp_asgi_proxy(scope: Any, receive: Any, send: Any) -> None:
    await _mcp_holder["app"](scope, receive, send)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    fresh_mcp = build_mcp_http_app()
    _mcp_holder["app"] = fresh_mcp
    lifespan_ctx = getattr(getattr(fresh_mcp, "router", None), "lifespan_context", None)
    if lifespan_ctx is not None:
        async with lifespan_ctx(fresh_mcp):
            yield
    else:
        yield


app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description="API REST + MCP Streamable HTTP 100% local de limpieza forense Unicode/C2PA/metadatos y reestructuracion deterministica.",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins) + ["https://chatgpt.com", "https://chat.openai.com"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


@app.middleware("http")
async def protect_mcp_endpoint(request: Request, call_next: Any) -> Any:
    """Si APP_ACCESS_KEY esta definida, exige Bearer token o X-Access-Key tambien en /mcp,
    y evita cache obsoleto de CDN/Cloudflare en activos estaticos y polling de trabajos."""
    if request.url.path.rstrip("/") == "/mcp" and settings.app_access_key and request.method != "OPTIONS":
        x_key = (request.headers.get("x-access-key") or "").strip()
        auth_hdr = (request.headers.get("authorization") or "").strip()
        bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        if x_key != settings.app_access_key and bearer != settings.app_access_key:
            return JSONResponse(
                {"error": "Autorizacion requerida para /mcp (Authorization: Bearer <APP_ACCESS_KEY> o X-Access-Key)."},
                status_code=401,
            )
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/") or path.startswith("/api/jobs/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["CDN-Cache-Control"] = "no-store"
        response.headers["Cloudflare-CDN-Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class TextProcessRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=250_000)
    language: str = Field(default="auto")
    intensity: int = Field(default=65, ge=0, le=100)
    zero_expansion: bool = Field(default=False)
    clean_ai_slop: bool = Field(default=True)
    vary_synonyms: bool = Field(default=True)
    vary_burstiness: bool = Field(default=True)
    strip_unicode: bool = Field(default=True)
    normalize_typography: bool = Field(default=True)
    smooth_em_dashes: bool = Field(default=True)
    is_latex: bool = Field(default=False)
    protected_terms: list[str] = Field(default_factory=list)
    seed: int | None = Field(default=2026)
    use_ollama: bool = Field(default=False)
    ollama_model: str | None = Field(default=None)
    use_neural: bool = Field(default=False)
    neural_model: str | None = Field(default=None)


class AuditRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=250_000)
    language: str = Field(default="auto")
    use_neural: bool = Field(default=False)
    neural_model: str | None = Field(default=None)


def verify_access_key(x_access_key: str | None = Header(default=None)) -> None:
    """Proteccion opcional por clave cuando se publica con APP_ACCESS_KEY en .env / Secrets."""
    if settings.app_access_key and (x_access_key or "").strip() != settings.app_access_key:
        raise HTTPException(status_code=401, detail="Clave de acceso requerida o incorrecta (X-Access-Key).")


def _asset_version(rel_path: str) -> str:
    target = STATIC_DIR / rel_path
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest()[:10]
    except OSError:
        return __version__


@app.get("/", include_in_schema=False)
def serve_index() -> HTMLResponse:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css_v = _asset_version("styles.css")
    js_v = _asset_version("app.js")
    html = html.replace('href="/static/styles.css"', f'href="/static/styles.css?v={css_v}"')
    html = html.replace('src="/static/app.js"', f'src="/static/app.js?v={js_v}"')
    return HTMLResponse(content=html)


@app.get("/api/ping")
def api_ping() -> dict[str, Any]:
    """Comprobacion instantanea (<1ms) sin consultar Ollama ni ai-detect."""
    return {"status": "ok", "version": __version__}


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    ollama = check_ollama_status()
    aidetect = check_aidetect_status()
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "version": __version__,
        "environment": settings.app_env,
        "local_only": True,
        "external_servers": 0,
        "zero_retention": settings.zero_retention_mode,
        "auth_required": bool(settings.app_access_key),
        "mcp_endpoint": "/mcp",
        "max_upload_mb": settings.max_upload_mb,
        "pdf_export": detect_pdf_export_engine(),
        "rules_inventory": get_rules_inventory(),
        "ollama": ollama.to_dict(),
        "aidetect": aidetect.to_dict(),
    }


@app.get("/api/ollama/status")
def api_ollama_status() -> dict[str, Any]:
    return check_ollama_status().to_dict()


@app.get("/api/aidetect/status")
def api_aidetect_status() -> dict[str, Any]:
    return check_aidetect_status().to_dict()


@app.post("/api/audit", dependencies=[Depends(verify_access_key)])
def api_audit(req: AuditRequest) -> dict[str, Any]:
    metrics = analyze_text(req.text, req.language)
    uni = audit_unicode_only(req.text)
    neural: dict[str, Any] | None = None
    if req.use_neural:
        try:
            neural = scan_text_neural(req.text, model=req.neural_model)
        except Exception as exc:
            neural = {"available": False, "error": f"Detector neuronal local no disponible ({exc})."}
    m_dict = metrics.to_dict()
    readiness = evaluate_academic_readiness(
        before_metrics=m_dict,
        after_metrics=m_dict,
        neural=neural,
    )
    return {
        "metrics": m_dict,
        "unicode": uni.to_dict(),
        "neural": neural,
        "readiness": readiness,
    }


@app.post("/api/process/text", dependencies=[Depends(verify_access_key)])
def api_process_text(req: TextProcessRequest) -> dict[str, Any]:
    opts = EngineOptions(
        language=req.language,
        intensity=req.intensity,
        zero_expansion=req.zero_expansion,
        clean_ai_slop=req.clean_ai_slop,
        vary_synonyms=req.vary_synonyms,
        vary_burstiness=req.vary_burstiness,
        strip_unicode=req.strip_unicode,
        normalize_typography=req.normalize_typography,
        smooth_em_dashes=req.smooth_em_dashes,
        is_latex=req.is_latex,
        protected_terms=req.protected_terms,
        seed=req.seed,
        use_ollama=req.use_ollama,
        ollama_model=req.ollama_model,
    )
    return process_text_full(
        req.text,
        opts,
        use_neural=req.use_neural,
        neural_model=req.neural_model,
    )


def _parse_terms(raw_terms: str) -> list[str]:
    if not raw_terms.strip():
        return []
    return [t.strip() for t in raw_terms.replace("\n", ",").split(",") if t.strip()]


_FILE_JOBS: dict[str, dict[str, Any]] = {}
_FILE_JOBS_LOCK = threading.Lock()
_JOB_TTL_SECONDS = 900.0


def _prune_old_jobs() -> None:
    now = time.monotonic()
    expired = [jid for jid, job in _FILE_JOBS.items() if (now - job["created_mono"]) > _JOB_TTL_SECONDS]
    for jid in expired:
        _FILE_JOBS.pop(jid, None)
    if len(_FILE_JOBS) > 20:
        oldest = sorted(_FILE_JOBS.items(), key=lambda kv: kv[1]["created_mono"])[:-20]
        for jid, _ in oldest:
            _FILE_JOBS.pop(jid, None)


@app.post("/api/jobs/file", dependencies=[Depends(verify_access_key)])
async def api_start_file_job(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    intensity: int = Form(65),
    zero_expansion: bool = Form(False),
    metadata_mode: str = Form("strip"),
    strip_hidden_white: bool = Form(True),
    protected_terms: str = Form(""),
    use_ollama: bool = Form(False),
    ollama_model: str = Form(""),
    use_neural: bool = Form(False),
    neural_model: str = Form(""),
    neural_full_doc: bool = Form(False),
) -> JSONResponse:
    """Inicia el procesamiento completo en segundo plano con progreso real (0-100%) y descarga binaria streaming."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="El archivo subido esta vacio.")
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"El archivo supera el limite local configurado de {settings.max_upload_mb} MB.",
        )

    filename = file.filename or "documento.txt"
    opts = EngineOptions(
        language=language,
        intensity=max(0, min(100, intensity)),
        zero_expansion=zero_expansion,
        protected_terms=_parse_terms(protected_terms),
        use_ollama=use_ollama,
        ollama_model=ollama_model or None,
    )
    meta_mode = metadata_mode if metadata_mode in {"strip", "neutralize"} else "strip"

    job_id = uuid.uuid4().hex[:12]
    now = time.monotonic()
    job_record: dict[str, Any] = {
        "job_id": job_id,
        "filename": filename,
        "metadata_mode": meta_mode,
        "status": "running",
        "progress_pct": 2,
        "stage": f"Archivo recibido ({len(raw_bytes) / 1024:.1f} KB). Iniciando motor...",
        "created_mono": now,
        "finished_mono": None,
        "error": None,
        "result": None,
        "output_bytes": None,
        "output_filename": None,
        "content_type": None,
        "file_category": None,
        "cleaned_text": "",
        "cached_pdf_bytes": None,
        "cached_docx_bytes": None,
    }
    with _FILE_JOBS_LOCK:
        _prune_old_jobs()
        _FILE_JOBS[job_id] = job_record

    def _on_progress(pct: int, stage: str) -> None:
        with _FILE_JOBS_LOCK:
            rec = _FILE_JOBS.get(job_id)
            if rec and rec["status"] == "running":
                rec["progress_pct"] = max(rec["progress_pct"], min(99, int(pct)))
                rec["stage"] = stage

    def _worker() -> None:
        try:
            file_res, report = process_file_full(
                raw_bytes,
                filename,
                opts,
                metadata_mode=meta_mode,
                strip_hidden_white=strip_hidden_white,
                use_neural=use_neural,
                neural_model=neural_model or None,
                neural_full_doc=neural_full_doc,
                progress_cb=_on_progress,
            )
            cat = file_res.file_category
            pdf_engine = detect_pdf_export_engine()
            can_docx = cat in {"docx", "pdf", "text", "latex"}
            can_pdf = cat == "pdf" or (cat in {"docx", "text", "latex"} and bool(pdf_engine.get("available")))
            stem = Path(file_res.output_filename).stem
            payload = {
                **report,
                "download": {
                    "filename": file_res.output_filename,
                    "content_type": file_res.content_type,
                    "url": f"/api/jobs/{job_id}/download?format=original",
                    "can_export_docx": can_docx,
                    "docx_filename": f"{stem}.docx",
                    "docx_url": f"/api/jobs/{job_id}/download?format=docx" if can_docx else None,
                    "can_export_pdf": can_pdf,
                    "pdf_filename": f"{stem}.pdf",
                    "pdf_url": f"/api/jobs/{job_id}/download?format=pdf" if can_pdf else None,
                    "pdf_engine": pdf_engine.get("engine"),
                    "report_html_filename": f"informe_{stem}.html",
                    "report_html_url": f"/api/jobs/{job_id}/report?format=html",
                    "report_json_filename": f"informe_{stem}.json",
                    "report_json_url": f"/api/jobs/{job_id}/report?format=json",
                },
            }
            with _FILE_JOBS_LOCK:
                rec = _FILE_JOBS.get(job_id)
                if rec:
                    rec["progress_pct"] = 100
                    rec["stage"] = f"Completado al 100% en {report['elapsed_ms'] / 1000:.1f}s."
                    rec["status"] = "done"
                    rec["finished_mono"] = time.monotonic()
                    rec["result"] = payload
                    rec["output_bytes"] = file_res.output_bytes
                    rec["output_filename"] = file_res.output_filename
                    rec["content_type"] = file_res.content_type
                    rec["file_category"] = cat
                    rec["cleaned_text"] = file_res.extracted_after_text or ""
        except Exception as exc:
            with _FILE_JOBS_LOCK:
                rec = _FILE_JOBS.get(job_id)
                if rec:
                    rec["status"] = "failed"
                    rec["error"] = f"No se pudo procesar el archivo: {exc}"
                    rec["finished_mono"] = time.monotonic()

    threading.Thread(target=_worker, name=f"purgalocal-job-{job_id}", daemon=True).start()
    return JSONResponse(content={"job_id": job_id})


@app.get("/api/jobs/{job_id}", dependencies=[Depends(verify_access_key)])
def api_get_file_job(job_id: str) -> JSONResponse:
    """Devuelve porcentaje real, etapa actual, tiempo transcurrido, ETA y enlaces de descarga streaming."""
    with _FILE_JOBS_LOCK:
        _prune_old_jobs()
        rec = _FILE_JOBS.get(job_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado o expirado.")

        now = time.monotonic()
        end_t = rec["finished_mono"] or now
        elapsed = max(0.1, end_t - rec["created_mono"])
        pct = rec["progress_pct"]

        eta_seconds: float | None = None
        if rec["status"] == "running" and 5 <= pct < 100:
            eta_seconds = round(elapsed * ((100 - pct) / pct), 1)
        elif rec["status"] == "done":
            eta_seconds = 0.0

        body: dict[str, Any] = {
            "job_id": rec["job_id"],
            "filename": rec["filename"],
            "status": rec["status"],
            "progress_pct": pct,
            "stage": rec["stage"],
            "elapsed_seconds": round(elapsed, 1),
            "eta_seconds": eta_seconds,
            "error": rec["error"],
        }
        if rec["status"] == "done":
            body["result"] = rec["result"]
    return JSONResponse(content=body)


@app.get("/api/jobs/{job_id}/download", dependencies=[Depends(verify_access_key)])
def api_download_file_job(job_id: str, format: str = "original") -> StreamingResponse:
    """Descarga binaria directa (streaming) en formato original, Word (.docx) o PDF (.pdf) limpio."""
    fmt = (format or "original").strip().lower()
    with _FILE_JOBS_LOCK:
        rec = _FILE_JOBS.get(job_id)
        if not rec or rec["status"] != "done" or rec["output_bytes"] is None:
            raise HTTPException(status_code=404, detail="Archivo no disponible o trabajo aun en curso.")
        out_bytes = rec["output_bytes"]
        out_name = rec["output_filename"] or "documento_limpio"
        out_mime = rec["content_type"] or "application/octet-stream"
        cat = rec["file_category"]
        meta_mode = rec["metadata_mode"]
        cleaned_text = rec["cleaned_text"]
        cached_pdf = rec["cached_pdf_bytes"]
        cached_docx = rec["cached_docx_bytes"]

    stem = Path(out_name).stem

    if fmt == "original":
        target_bytes, target_name, target_mime = out_bytes, out_name, out_mime
    elif fmt == "docx":
        if cat == "docx":
            target_bytes, target_name, target_mime = (
                out_bytes,
                f"{stem}.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        elif cleaned_text.strip():
            if cached_docx is None:
                cached_docx = build_clean_docx_from_text(cleaned_text, metadata_mode=meta_mode)
                with _FILE_JOBS_LOCK:
                    if job_id in _FILE_JOBS:
                        _FILE_JOBS[job_id]["cached_docx_bytes"] = cached_docx
            target_bytes, target_name, target_mime = (
                cached_docx,
                f"{stem}.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        else:
            raise HTTPException(status_code=400, detail="Este tipo de archivo no se puede exportar a Word (.docx).")
    elif fmt == "pdf":
        if cat == "pdf":
            target_bytes, target_name, target_mime = out_bytes, f"{stem}.pdf", "application/pdf"
        elif cat in {"docx", "text", "latex"}:
            if cached_pdf is None:
                source_docx = out_bytes if cat == "docx" else build_clean_docx_from_text(cleaned_text, metadata_mode=meta_mode)
                try:
                    cached_pdf, _ = convert_docx_bytes_to_clean_pdf(source_docx, metadata_mode=meta_mode)
                except Exception as exc:
                    raise HTTPException(status_code=500, detail=f"Error al generar PDF limpio: {exc}") from exc
                with _FILE_JOBS_LOCK:
                    if job_id in _FILE_JOBS:
                        _FILE_JOBS[job_id]["cached_pdf_bytes"] = cached_pdf
            target_bytes, target_name, target_mime = cached_pdf, f"{stem}.pdf", "application/pdf"
        else:
            raise HTTPException(status_code=400, detail="Este tipo de archivo no se puede exportar a PDF.")
    else:
        raise HTTPException(status_code=400, detail="Formato invalido. Usa: original, docx o pdf.")

    safe_name = quote(target_name)
    return StreamingResponse(
        io.BytesIO(target_bytes),
        media_type=target_mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"},
    )


@app.get("/api/jobs/{job_id}/report", dependencies=[Depends(verify_access_key)])
def api_download_file_report(job_id: str, format: str = "html") -> StreamingResponse:
    """Descarga el informe forense y neuronal completo en HTML imprimible o JSON."""
    fmt = (format or "html").strip().lower()
    with _FILE_JOBS_LOCK:
        rec = _FILE_JOBS.get(job_id)
        if not rec or rec["status"] != "done" or not rec["result"]:
            raise HTTPException(status_code=404, detail="Informe no disponible o trabajo aun en curso.")
        result_payload = rec["result"]
        out_name = rec["output_filename"] or rec["filename"] or "documento"

    stem = Path(out_name).stem
    if fmt == "json":
        raw = build_report_json_bytes(result_payload)
        fname = f"informe_{stem}.json"
        mime = "application/json; charset=utf-8"
    elif fmt == "html":
        raw = build_report_html_bytes(result_payload, title=rec["filename"])
        fname = f"informe_{stem}.html"
        mime = "text/html; charset=utf-8"
    else:
        raise HTTPException(status_code=400, detail="Formato de informe invalido. Usa: html o json.")

    safe_name = quote(fname)
    return StreamingResponse(
        io.BytesIO(raw),
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"},
    )


@app.post("/api/report/export", dependencies=[Depends(verify_access_key)])
async def api_export_text_report(request: Request, format: str = "html") -> StreamingResponse:
    """Exporta un informe de auditoria/limpieza de texto en HTML imprimible o JSON."""
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload JSON invalido.")
    fmt = (format or "html").strip().lower()
    if fmt == "json":
        raw = build_report_json_bytes(payload)
        fname = "informe_texto_purgalocal.json"
        mime = "application/json; charset=utf-8"
    elif fmt == "html":
        raw = build_report_html_bytes(payload, title="Auditoría de Texto — PurgaLocal Studio")
        fname = "informe_texto_purgalocal.html"
        mime = "text/html; charset=utf-8"
    else:
        raise HTTPException(status_code=400, detail="Formato invalido. Usa: html o json.")

    safe_name = quote(fname)
    return StreamingResponse(
        io.BytesIO(raw),
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"},
    )


@app.post("/api/process/file", dependencies=[Depends(verify_access_key)])
async def api_process_file(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    intensity: int = Form(65),
    zero_expansion: bool = Form(False),
    metadata_mode: str = Form("strip"),
    protected_terms: str = Form(""),
    use_ollama: bool = Form(False),
    ollama_model: str = Form(""),
    use_neural: bool = Form(False),
    neural_model: str = Form(""),
) -> JSONResponse:
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="El archivo subido esta vacio.")
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"El archivo supera el limite local configurado de {settings.max_upload_mb} MB.",
        )

    opts = EngineOptions(
        language=language,
        intensity=max(0, min(100, intensity)),
        zero_expansion=zero_expansion,
        protected_terms=_parse_terms(protected_terms),
        use_ollama=use_ollama,
        ollama_model=ollama_model or None,
    )

    try:
        file_res, report = process_file_full(
            raw_bytes,
            file.filename or "documento.txt",
            opts,
            metadata_mode=metadata_mode if metadata_mode in {"strip", "neutralize"} else "strip",
            use_neural=use_neural,
            neural_model=neural_model or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo procesar el archivo: {exc}") from exc

    payload = {
        **report,
        "download": {
            "filename": file_res.output_filename,
            "content_type": file_res.content_type,
            "base64": base64.b64encode(file_res.output_bytes).decode("ascii"),
        },
    }
    return JSONResponse(content=payload)


@app.post("/api/process/file/download", dependencies=[Depends(verify_access_key)])
async def api_process_file_download(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    intensity: int = Form(65),
    zero_expansion: bool = Form(False),
    metadata_mode: str = Form("strip"),
    protected_terms: str = Form(""),
) -> StreamingResponse:
    """Endpoint directo para clientes CLI/cURL que devuelve el archivo binario limpio."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="El archivo subido esta vacio.")
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail=f"Supera el limite de {settings.max_upload_mb} MB.")

    opts = EngineOptions(
        language=language,
        intensity=max(0, min(100, intensity)),
        zero_expansion=zero_expansion,
        protected_terms=_parse_terms(protected_terms),
    )
    file_res, report = process_file_full(
        raw_bytes,
        file.filename or "documento.txt",
        opts,
        metadata_mode=metadata_mode if metadata_mode in {"strip", "neutralize"} else "strip",
    )

    safe_name = quote(file_res.output_filename)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}",
        "X-PurgaLocal-Metadata-Removed": str(len(file_res.metadata_removed)),
        "X-PurgaLocal-Unicode-Purged": str(file_res.unicode_removed_count),
        "X-PurgaLocal-C2PA-Detected": str(file_res.c2pa_detected).lower(),
        "X-PurgaLocal-Elapsed-Ms": str(report["elapsed_ms"]),
    }
    return StreamingResponse(io.BytesIO(file_res.output_bytes), media_type=file_res.content_type, headers=headers)


# Montar MCP Streamable HTTP al final para exponer /mcp sin redireccion 307 y sin interferir con / o /api/*
app.mount("/", _mcp_asgi_proxy)
