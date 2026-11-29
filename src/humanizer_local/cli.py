"""Interfaz de linea de comandos (CLI) de PurgaLocal Studio."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from humanizer_local.config import settings
from humanizer_local.core.ollama_client import check_ollama_status
from humanizer_local.core.pipeline import process_file_full, process_text_full
from humanizer_local.core.stylometry import analyze_text
from humanizer_local.core.text_engine import EngineOptions
from humanizer_local.core.unicode_forensics import audit_unicode_only

app = typer.Typer(
    name="purgalocal",
    help="PurgaLocal Studio — Limpieza forense Unicode/C2PA/metadatos y reestructuracion 100% local.",
    no_args_is_help=True,
)
console = Console()


@app.command("serve")
def serve(
    host: str = typer.Option(settings.app_host, "--host", "-h", help="Direccion de enlace local."),
    port: int = typer.Option(settings.app_port, "--port", "-p", help="Puerto HTTP local."),
    reload: bool = typer.Option(False, "--reload", help="Recarga automatica en desarrollo."),
) -> None:
    """Levanta el servidor web y API REST 100% local."""
    console.print(f"[bold green]PurgaLocal Studio[/bold green] iniciando en [cyan]http://{host}:{port}[/cyan] (100% local, 0 servidores externos)")
    uvicorn.run("humanizer_local.web.app:app", host=host, port=port, reload=reload)


@app.command("audit")
def audit(
    target: str = typer.Argument(..., help="Ruta a archivo (.txt, .md, .tex, .docx, .pdf, codigo) o texto directo."),
    language: str = typer.Option("auto", "--lang", "-l", help="Idioma: auto, es o en."),
    as_json: bool = typer.Option(False, "--json", help="Imprimir salida estructurada en JSON."),
) -> None:
    """Audita huellas Unicode, clichés IA, entropia ZipPy y burstiness sin modificar el archivo."""
    path = Path(target)
    if path.exists() and path.is_file():
        raw_bytes = path.read_bytes()
        if path.suffix.lower() in {".docx", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".zip"}:
            _, report = process_file_full(raw_bytes, path.name, EngineOptions(language=language, intensity=0))
            if as_json:
                console.print_json(json.dumps(report, ensure_ascii=False))
                return
            console.print(f"[bold]Archivo:[/bold] {path.name} ({report['file']['file_category']})")
            console.print(f"[bold]C2PA detectado:[/bold] {report['file']['c2pa_detected']}")
            console.print(f"[bold]Metadatos detectados:[/bold] {report['file']['metadata_removed_count']}")
            for m in report["file"]["metadata_removed"][:12]:
                console.print(f"  - {m}")
            if report["before_metrics"]:
                bm = report["before_metrics"]
                console.print(f"[bold]Palabras:[/bold] {bm['word_count']} | [bold]Clichés IA:[/bold] {bm['ai_slop_hits']} | [bold]Unicode ocultos:[/bold] {bm['unicode_artifacts_count']} | [bold]Riesgo uniformidad:[/bold] {bm['uniformity_risk_score']}/100")
            return
        text = raw_bytes.decode("utf-8", errors="replace")
    else:
        text = target

    metrics = analyze_text(text, language)
    uni = audit_unicode_only(text)
    payload = {"metrics": metrics.to_dict(), "unicode": uni.to_dict()}

    if as_json:
        console.print_json(json.dumps(payload, ensure_ascii=False))
        return

    table = Table(title="Auditoria Forense Local (100% Offline)")
    table.add_column("Metrica", style="cyan")
    table.add_column("Valor", style="bold")
    table.add_row("Idioma detectado", metrics.language.upper())
    table.add_row("Palabras / Oraciones", f"{metrics.word_count} / {metrics.sentence_count}")
    table.add_row("Caracteres Unicode ocultos / anomalos", str(uni.total_removed_or_normalized))
    table.add_row("Clichés IA detectados", f"{metrics.ai_slop_hits} ({', '.join(metrics.ai_slop_matches[:5]) or 'ninguno'})")
    table.add_row("Guiones largos (—)", str(metrics.em_dash_count))
    table.add_row("Burstiness (CV longitud oraciones)", f"{metrics.burstiness_cv:.3f}")
    table.add_row("Diversidad lexica (MATTR)", f"{metrics.mattr:.3f}")
    table.add_row("Entropia ZipPy (LZMA ratio)", f"{metrics.zippy_lzma_ratio:.4f}")
    table.add_row("Indice de uniformidad (0-100)", f"{metrics.uniformity_risk_score:.1f}")
    console.print(table)


@app.command("clean")
def clean(
    input_path: Path = typer.Argument(..., exists=True, help="Archivo de entrada (.docx, .pdf, .tex, .md, .txt, codigo, imagen, .zip)."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Ruta del archivo de salida limpio."),
    language: str = typer.Option("auto", "--lang", "-l", help="Idioma: auto, es o en."),
    intensity: int = typer.Option(65, "--intensity", "-i", min=0, max=100, help="Intensidad de reestructuracion (0-100)."),
    zero_expansion: bool = typer.Option(False, "--zero-expansion", help="Modo Cero Expansion (1:1 en palabras)."),
    metadata_mode: str = typer.Option("strip", "--metadata-mode", help="Modo metadatos: strip o neutralize."),
    use_ollama: bool = typer.Option(False, "--ollama", help="Activar pasada opcional con Ollama local."),
    ollama_model: Optional[str] = typer.Option(None, "--ollama-model", help="Nombre del modelo Ollama local."),
    report_json: Optional[Path] = typer.Option(None, "--report", help="Guardar reporte forense JSON en ruta."),
) -> None:
    """Limpia un archivo localmente y escribe el archivo limpio sin modificar el original."""
    opts = EngineOptions(
        language=language,
        intensity=intensity,
        zero_expansion=zero_expansion,
        use_ollama=use_ollama,
        ollama_model=ollama_model,
    )
    raw_bytes = input_path.read_bytes()
    file_res, report = process_file_full(raw_bytes, input_path.name, opts, metadata_mode=metadata_mode)

    out_path = output or input_path.with_name(file_res.output_filename)
    out_path.write_bytes(file_res.output_bytes)

    if report_json:
        report_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    console.print(f"[bold green]Archivo limpio generado:[/bold green] {out_path}")
    console.print(
        f"Tiempo: {report['elapsed_ms']} ms | Unicode purgados: {file_res.unicode_removed_count} | "
        f"Metadatos eliminados: {len(file_res.metadata_removed)} | C2PA detectado: {file_res.c2pa_detected}"
    )


@app.command("ollama-status")
def ollama_status() -> None:
    """Verifica si Ollama esta disponible localmente en 127.0.0.1:11434."""
    status = check_ollama_status()
    console.print_json(json.dumps(status.to_dict(), ensure_ascii=False))
