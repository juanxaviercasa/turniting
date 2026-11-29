"""Servidor MCP (Model Context Protocol) de PurgaLocal Studio.

Soporta dos transportes estandar:
1. STDIO local (`purgalocal-mcp`): para Antigravity, Claude Desktop, Cursor, Windsurf y VS Code.
   Permite limpiar/auditar tanto texto como archivos locales (.docx, .pdf, .tex, imagenes C2PA, .zip).
2. Streamable HTTP (`/mcp` montado en FastAPI): para ChatGPT (Connectors / Apps MCP),
   Antigravity remoto y cualquier cliente HTTP MCP sobre HTTPS (`https://purgalocal.sistemazenit.com/mcp`).
   Por seguridad, en modo HTTP remoto las herramientas de lectura de rutas del disco local
   estan desactivadas por defecto (solo procesamiento seguro en memoria RAM).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from humanizer_local import __version__
from humanizer_local.config import settings
from humanizer_local.core.aidetect_client import check_aidetect_status, scan_text_neural
from humanizer_local.core.ollama_client import check_ollama_status
from humanizer_local.core.pipeline import process_file_full, process_text_full
from humanizer_local.core.rules_loader import get_rules_inventory
from humanizer_local.core.stylometry import analyze_text
from humanizer_local.core.text_engine import EngineOptions
from humanizer_local.core.unicode_forensics import audit_unicode_only, scrub_unicode

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _MCPServer
    _IS_SDK_V2 = True
except ImportError:  # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]
    _IS_SDK_V2 = False

try:
    from mcp.types import ToolAnnotations
except ImportError:  # pragma: no cover
    ToolAnnotations = None

try:
    from mcp.server.transport_security import TransportSecuritySettings
except ImportError:  # pragma: no cover
    TransportSecuritySettings = None

MCP_INSTRUCTIONS = (
    "PurgaLocal Studio ejecuta limpieza forense de caracteres Unicode invisibles/homoglifos, "
    "purga de metadatos y C2PA en documentos (.docx, .pdf, .tex, imagenes, codigo, .zip), "
    "reestructuracion deterministica bilingue (espanol e ingles, 0% IA por defecto) y auditoria "
    "estilometrica/neuronal local (ZipPy LZMA, burstiness, MATTR y ai-detect RAID). "
    "Todo el procesamiento ocurre 100% en local/memoria sin telemetria."
)


def _annot(**kwargs: Any) -> Any:
    return ToolAnnotations(**kwargs) if ToolAnnotations else None


def _parse_terms(protected_terms: str | list[str] | None) -> list[str]:
    if not protected_terms:
        return []
    if isinstance(protected_terms, list):
        return [str(t).strip() for t in protected_terms if str(t).strip()]
    return [t.strip() for t in str(protected_terms).replace("\n", ",").split(",") if t.strip()]


def create_mcp_server(*, include_local_file_tools: bool = True) -> Any:
    """Construye una instancia del servidor MCP con herramientas seguras segun el transporte."""
    kwargs: dict[str, Any] = {"instructions": MCP_INSTRUCTIONS}
    if _IS_SDK_V2:
        kwargs["version"] = __version__
    server = _MCPServer("purgalocal-studio", **kwargs)

    @server.tool(
        annotations=_annot(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def clean_text(
        text: str,
        language: str = "auto",
        intensity: int = 65,
        zero_expansion: bool = False,
        is_latex: bool = False,
        protected_terms: str = "",
        use_neural: bool = False,
        neural_model: str = "",
        use_ollama: bool = False,
        ollama_model: str = "",
    ) -> str:
        """Limpia y reestructura texto en espanol o ingles 100% en local.

        Purga Unicode invisible (ancho cero, Tags U+E0000, Bidi, homoglifos), suaviza guiones largos
        y cliches de IA, aplica variacion lexica/burstiness respetando formulas/citas y devuelve el
        texto limpio junto con metricas Antes vs. Despues (ZipPy, burstiness, MATTR y opcionalmente
        deteccion neuronal local ai-detect).
        """
        opts = EngineOptions(
            language=language,
            intensity=max(0, min(100, int(intensity))),
            zero_expansion=bool(zero_expansion),
            is_latex=bool(is_latex),
            protected_terms=_parse_terms(protected_terms),
            use_ollama=bool(use_ollama),
            ollama_model=ollama_model.strip() or None,
        )
        res = process_text_full(
            text,
            opts,
            use_neural=bool(use_neural),
            neural_model=neural_model.strip() or None,
        )
        compact = {
            "cleaned_text": res["cleaned_text"],
            "language": res["language"],
            "elapsed_ms": res["elapsed_ms"],
            "deltas": res["deltas"],
            "before_metrics": res["before_metrics"],
            "after_metrics": res["after_metrics"],
            "unicode_purged": res["stages"]["unicode"],
            "deterministic_summary": res["stages"]["deterministic"],
            "ollama": res["stages"]["ollama"],
            "neural": res.get("neural"),
        }
        return json.dumps(compact, ensure_ascii=False, indent=2)

    @server.tool(
        annotations=_annot(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def audit_text(
        text: str,
        language: str = "auto",
        use_neural: bool = False,
        neural_model: str = "",
    ) -> str:
        """Audita un texto sin modificarlo: detecta huellas Unicode ocultas, cliches IA, entropia ZipPy, burstiness, MATTR y (opcional) puntaje neuronal local."""
        metrics = analyze_text(text, language)
        uni = audit_unicode_only(text)
        neural: dict[str, Any] | None = None
        if use_neural:
            try:
                neural = scan_text_neural(text, model=neural_model.strip() or None)
            except Exception as exc:
                neural = {"available": False, "error": str(exc)}
        return json.dumps(
            {
                "metrics": metrics.to_dict(),
                "unicode": uni.to_dict(),
                "neural": neural,
            },
            ensure_ascii=False,
            indent=2,
        )

    @server.tool(
        annotations=_annot(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def scrub_unicode_text(
        text: str,
        normalize_typography: bool = True,
        smooth_em_dashes: bool = True,
    ) -> str:
        """Purga exclusivamente caracteres Unicode ocultos (ancho cero, Tags, Bidi, homoglifos) y tipografia IA sin reescribir palabras ni cambiar redaccion."""
        report = scrub_unicode(
            text,
            strip_invisible=True,
            normalize_spaces=True,
            normalize_homoglyphs=True,
            normalize_typography=bool(normalize_typography),
            smooth_em_dashes=bool(smooth_em_dashes),
        )
        return json.dumps(
            {
                "cleaned_text": report.cleaned_text,
                "report": report.to_dict(),
            },
            ensure_ascii=False,
            indent=2,
        )

    @server.tool(
        annotations=_annot(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def detect_ai_neural(
        text: str,
        model: str = "",
    ) -> str:
        """Analiza un texto usando el detector neuronal local ai-detect (ONNX/PyTorch en 127.0.0.1:8765, calibrado para ingles) y devuelve probabilidad calibrada y diagnostico por oracion."""
        try:
            res = scan_text_neural(text, model=model.strip() or None)
        except Exception as exc:
            res = {"available": False, "error": f"Detector neuronal local no disponible: {exc}"}
        return json.dumps(res, ensure_ascii=False, indent=2)

    @server.tool(
        annotations=_annot(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def system_status() -> str:
        """Devuelve el estado 100% local de PurgaLocal Studio, reglas ES/EN cargadas, modelos neuronales ai-detect listos y estado de Ollama local."""
        return json.dumps(
            {
                "app_name": settings.app_name,
                "version": __version__,
                "local_only": True,
                "zero_retention": settings.zero_retention_mode,
                "rules_inventory": get_rules_inventory(),
                "aidetect": check_aidetect_status().to_dict(),
                "ollama": check_ollama_status().to_dict(),
            },
            ensure_ascii=False,
            indent=2,
        )

    if include_local_file_tools:

        @server.tool(
            annotations=_annot(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False),
        )
        def clean_local_file(
            input_path: str,
            output_path: str = "",
            language: str = "auto",
            intensity: int = 65,
            zero_expansion: bool = False,
            metadata_mode: str = "strip",
            protected_terms: str = "",
            use_neural: bool = False,
            neural_model: str = "",
        ) -> str:
            """Limpia un archivo local (.docx, .pdf, .tex, .md, .txt, codigo, imagen C2PA o .zip) y guarda una copia limpia sin sobrescribir el original."""
            src = Path(input_path).expanduser().resolve()
            if not src.exists() or not src.is_file():
                return json.dumps({"error": f"Archivo no encontrado: {src}"}, ensure_ascii=False)

            raw_bytes = src.read_bytes()
            if len(raw_bytes) > settings.max_upload_bytes:
                return json.dumps(
                    {"error": f"El archivo supera el limite de {settings.max_upload_mb} MB."},
                    ensure_ascii=False,
                )

            opts = EngineOptions(
                language=language,
                intensity=max(0, min(100, int(intensity))),
                zero_expansion=bool(zero_expansion),
                protected_terms=_parse_terms(protected_terms),
            )
            file_res, report = process_file_full(
                raw_bytes,
                src.name,
                opts,
                metadata_mode=metadata_mode if metadata_mode in {"strip", "neutralize"} else "strip",
                use_neural=bool(use_neural),
                neural_model=neural_model.strip() or None,
            )
            dst = Path(output_path).expanduser().resolve() if output_path.strip() else src.with_name(file_res.output_filename)
            dst.write_bytes(file_res.output_bytes)

            return json.dumps(
                {
                    "input_path": str(src),
                    "output_path": str(dst),
                    "elapsed_ms": report["elapsed_ms"],
                    "file": report["file"],
                    "before_metrics": report["before_metrics"],
                    "after_metrics": report["after_metrics"],
                    "neural": report["neural"],
                },
                ensure_ascii=False,
                indent=2,
            )

        @server.tool(
            annotations=_annot(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
        )
        def audit_local_file(
            input_path: str,
            language: str = "auto",
            use_neural: bool = False,
            neural_model: str = "",
        ) -> str:
            """Audita un archivo local (.docx, .pdf, imagen PNG/JPG/WebP, codigo o .zip) sin escribir cambios en disco: detecta metadatos, C2PA, Unicode oculto y riesgo IA."""
            src = Path(input_path).expanduser().resolve()
            if not src.exists() or not src.is_file():
                return json.dumps({"error": f"Archivo no encontrado: {src}"}, ensure_ascii=False)

            raw_bytes = src.read_bytes()
            _, report = process_file_full(
                raw_bytes,
                src.name,
                EngineOptions(language=language, intensity=0),
                use_neural=bool(use_neural),
                neural_model=neural_model.strip() or None,
            )
            return json.dumps(
                {
                    "input_path": str(src),
                    "elapsed_ms": report["elapsed_ms"],
                    "file": report["file"],
                    "before_metrics": report["before_metrics"],
                    "neural": report["neural"],
                },
                ensure_ascii=False,
                indent=2,
            )

    return server


def build_mcp_http_app() -> Any:
    """Construye el sub-app ASGI Streamable HTTP en `/mcp` compatible con ChatGPT, Antigravity y Cloudflare Tunnel."""
    http_mcp = create_mcp_server(include_local_file_tools=settings.mcp_allow_http_local_files)
    if _IS_SDK_V2:
        sec = (
            TransportSecuritySettings(enable_dns_rebinding_protection=False)
            if TransportSecuritySettings is not None
            else None
        )
        return http_mcp.streamable_http_app(
            streamable_http_path="/mcp",
            json_response=True,
            stateless_http=True,
            transport_security=sec,
            host="0.0.0.0",
        )
    # Compatibilidad SDK 1.x
    return http_mcp.streamable_http_app()


def main() -> None:
    """Punto de entrada CLI `purgalocal-mcp` (STDIO por defecto, o Streamable HTTP standalone)."""
    parser = argparse.ArgumentParser(description="Servidor MCP de PurgaLocal Studio (STDIO / Streamable HTTP).")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="Transporte MCP (stdio por defecto para Antigravity/Claude/Cursor).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host para transporte streamable-http.")
    parser.add_argument("--port", type=int, default=8001, help="Puerto para transporte streamable-http.")
    args = parser.parse_args()

    if args.transport == "streamable-http":
        server = create_mcp_server(include_local_file_tools=settings.mcp_allow_http_local_files)
        server.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        server = create_mcp_server(include_local_file_tools=True)
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
