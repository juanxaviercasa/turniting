"""Servidor FastAPI y API REST 100% local para PurgaLocal Studio."""

from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import io
import json
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from humanizer_local import __version__
from humanizer_local.config import STATIC_DIR, settings
from humanizer_local.core.aidetect_client import check_aidetect_status, scan_text_neural
from humanizer_local.core.ollama_client import check_ollama_status
from humanizer_local.core.pipeline import process_file_full, process_text_full
from humanizer_local.core.rules_loader import get_rules_inventory
from humanizer_local.core.stylometry import analyze_text
from humanizer_local.core.text_engine import EngineOptions
from humanizer_local.core.unicode_forensics import audit_unicode_only
from humanizer_local.mcp_server import build_mcp_http_app

mcp_http_app = build_mcp_http_app()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    lifespan_ctx = getattr(getattr(mcp_http_app, "router", None), "lifespan_context", None)
    if lifespan_ctx is not None:
        async with lifespan_ctx(mcp_http_app):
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
    """Si APP_ACCESS_KEY esta definida, exige Bearer token o X-Access-Key tambien en /mcp."""
    if request.url.path.rstrip("/") == "/mcp" and settings.app_access_key and request.method != "OPTIONS":
        x_key = (request.headers.get("x-access-key") or "").strip()
        auth_hdr = (request.headers.get("authorization") or "").strip()
        bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        if x_key != settings.app_access_key and bearer != settings.app_access_key:
            return JSONResponse(
                {"error": "Autorizacion requerida para /mcp (Authorization: Bearer <APP_ACCESS_KEY> o X-Access-Key)."},
                status_code=401,
            )
    return await call_next(request)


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


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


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
    return {
        "metrics": metrics.to_dict(),
        "unicode": uni.to_dict(),
        "neural": neural,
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
app.mount("/", mcp_http_app)
