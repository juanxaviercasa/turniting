"""Exportadores locales de alta fidelidad (.docx <-> .pdf) con purga forense de metadatos.

Soporta:
1. DOCX -> PDF de fidelidad nativa (conserva ecuaciones OMML, tablas, margenes APA, indices e imagenes):
   - Windows: Microsoft Word COM headless (`ExportAsFixedFormat`, wdExportFormatPDF=17) si esta instalado.
   - Linux/macOS/Docker: LibreOffice (`soffice --headless --convert-to pdf`) si esta instalado.
   - Siempre ejecuta una pasada final con `pypdf` para purgar /Info y XMP /Metadata del PDF exportado.
2. Texto limpio -> DOCX estructurado (para exportar a Word desde PDF, Markdown, LaTeX o texto).
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from docx import Document
from pypdf import PdfReader, PdfWriter

_EXPORT_LOCK = threading.Lock()


def _find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for cand in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if Path(cand).exists():
            return cand
    return None


def _has_word_com() -> bool:
    if os.name != "nt":
        return False
    try:
        import win32com.client  # noqa: F401
        import pythoncom  # noqa: F401
        return True
    except ImportError:
        return False


def detect_pdf_export_engine() -> dict[str, Any]:
    """Informa que motor local de conversion DOCX -> PDF esta disponible en este equipo."""
    if _has_word_com():
        return {"available": True, "engine": "Microsoft Word COM (fidelidad nativa)"}
    soffice = _find_soffice()
    if soffice:
        return {"available": True, "engine": f"LibreOffice ({soffice})"}
    return {
        "available": False,
        "engine": None,
        "note": "Instala LibreOffice o Microsoft Word para exportar .docx a .pdf conservando tablas y ecuaciones.",
    }


def _scrub_pdf_metadata_bytes(pdf_bytes: bytes, metadata_mode: str = "strip") -> bytes:
    """Purga /Info y XMP /Metadata del PDF recien generado (100% lossless)."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)

    if metadata_mode == "neutralize":
        writer.add_metadata({"/Producer": "PDF Document", "/Creator": "Document Editor"})
    else:
        writer.add_metadata({})

    if "/Metadata" in writer._root_object:
        del writer._root_object["/Metadata"]

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _convert_via_word_com(src_docx: Path, dst_pdf: Path) -> None:
    """Ejecuta Word COM en un subproceso STA aislado para evitar conflictos de hilos con FastAPI/anyio."""
    script = (
        "import sys, pythoncom, win32com.client\n"
        "src, dst = sys.argv[1], sys.argv[2]\n"
        "pythoncom.CoInitialize()\n"
        "word = win32com.client.DispatchEx('Word.Application')\n"
        "word.Visible = False\n"
        "word.DisplayAlerts = 0\n"
        "doc = None\n"
        "try:\n"
        "    doc = word.Documents.Open(src, ReadOnly=True)\n"
        "    try:\n"
        "        doc.ExportAsFixedFormat(dst, 17)\n"
        "    except Exception:\n"
        "        doc.SaveAs2(dst, FileFormat=17)\n"
        "finally:\n"
        "    if doc is not None:\n"
        "        try: doc.Close(False)\n"
        "        except Exception: pass\n"
        "    try: word.Quit()\n"
        "    except Exception: pass\n"
        "    pythoncom.CoUninitialize()\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script, str(src_docx.resolve()), str(dst_pdf.resolve())],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode != 0 or not dst_pdf.exists():
        raise RuntimeError(f"Word COM fallo (code={proc.returncode}): {proc.stderr or proc.stdout}")


def _convert_via_libreoffice(soffice_bin: str, src_docx: Path, out_dir: Path) -> Path:
    cmd = [
        soffice_bin,
        "--headless",
        "--nologo",
        "--nofirststartwizard",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(src_docx),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    dst_pdf = out_dir / f"{src_docx.stem}.pdf"
    if proc.returncode != 0 or not dst_pdf.exists():
        raise RuntimeError(f"LibreOffice fallo al convertir a PDF: {proc.stderr or proc.stdout}")
    return dst_pdf


def convert_docx_bytes_to_clean_pdf(
    docx_bytes: bytes,
    *,
    metadata_mode: str = "strip",
) -> tuple[bytes, str]:
    """Convierte un .docx limpio a PDF manteniendo 100% de formato y purga metadatos del PDF."""
    with _EXPORT_LOCK:
        with tempfile.TemporaryDirectory(prefix="purgalocal_pdf_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            src_docx = tmp_path / "documento_limpio.docx"
            dst_pdf = tmp_path / "documento_limpio.pdf"
            src_docx.write_bytes(docx_bytes)

            engine_used = ""
            word_err: Exception | None = None

            if _has_word_com():
                try:
                    _convert_via_word_com(src_docx, dst_pdf)
                    engine_used = "Microsoft Word COM"
                except Exception as exc:
                    word_err = exc

            if not dst_pdf.exists():
                soffice = _find_soffice()
                if soffice:
                    dst_pdf = _convert_via_libreoffice(soffice, src_docx, tmp_path)
                    engine_used = "LibreOffice"
                else:
                    detail = f" (Word COM: {word_err})" if word_err else ""
                    raise RuntimeError(
                        "No se encontro Microsoft Word ni LibreOffice para exportar .docx a .pdf." + detail
                    )

            raw_pdf = dst_pdf.read_bytes()

    clean_pdf = _scrub_pdf_metadata_bytes(raw_pdf, metadata_mode=metadata_mode)
    return clean_pdf, engine_used


def build_clean_docx_from_text(
    text: str,
    *,
    metadata_mode: str = "strip",
) -> bytes:
    """Construye un documento Word (.docx) limpio a partir de texto extraido (ej. desde PDF/MD/TXT)."""
    from humanizer_local.core.doc_processor import _sanitize_docx_package

    doc = Document()
    for block in text.split("\n"):
        cleaned_line = block.strip()
        if cleaned_line:
            doc.add_paragraph(cleaned_line)
    buf = io.BytesIO()
    doc.save(buf)
    clean_bytes, _, _ = _sanitize_docx_package(buf.getvalue(), metadata_mode=metadata_mode)
    return clean_bytes
