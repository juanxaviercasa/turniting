"""Capa 2B — Procesador multi-formato in-place con limpieza forense de metadatos y C2PA.

Formatos soportados 100% en memoria (zero-retention):
- .docx: edicion in-place preservando estilos XML, negritas, tablas, encabezados y pies;
  limpieza de docProps (core/app/custom), comentarios, historial w:rsid* e imagenes embebidas (C2PA/EXIF).
- .pdf: limpieza real de diccionario /Info y flujo XMP /Metadata + auditoria del texto extraido.
- .tex: proteccion estricta de ecuaciones y comandos LaTeX.
- .md / .txt: limpieza Unicode + reestructuracion respetando bloques de codigo.
- Codigo fuente (.py, .js, .ts, .java, .cpp, .c, .cs, .go, .rs, .sql, .sh, .html, .css, etc.):
  purga Unicode + limpieza SOLO de comentarios sin tocar logica ni strings.
- Imagenes (.png, .jpg, .jpeg, .webp): purga binaria lossless de C2PA/JUMBF, EXIF, XMP y prompts IA.
- Lotes .zip: procesamiento recursivo seguro en memoria con reporte JSON incluido.
"""

from __future__ import annotations

import io
import json
import posixpath
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from docx import Document
from lxml import etree
from pypdf import PdfReader, PdfWriter

from humanizer_local.core.metadata_media import scrub_image_bytes
from humanizer_local.core.text_engine import EngineOptions, transform_source_code_comments
from humanizer_local.core.unicode_forensics import scrub_unicode

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".c", ".cpp", ".h", ".hpp",
    ".cs", ".go", ".rs", ".php", ".rb", ".sh", ".bash", ".sql", ".html", ".htm", ".css",
}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".tex", ".rst"}

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
RSID_ATTRS = {
    f"{{{W_NS}}}rsidR",
    f"{{{W_NS}}}rsidRPr",
    f"{{{W_NS}}}rsidP",
    f"{{{W_NS}}}rsidTr",
    f"{{{W_NS}}}rsidSect",
    f"{{{W_NS}}}rsidDel",
    f"{{{W_NS}}}rsidRDefault",
}

TextProcessorFn = Callable[[str, EngineOptions], str]
ProgressCb = Callable[[int, str], None]


@dataclass
class FileProcessResult:
    filename: str
    output_filename: str
    content_type: str
    output_bytes: bytes
    file_category: str
    metadata_removed: list[str] = field(default_factory=list)
    c2pa_detected: bool = False
    unicode_removed_count: int = 0
    extracted_before_text: str = ""
    extracted_after_text: str = ""
    extra_details: dict[str, Any] = field(default_factory=dict)

    def summary_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "output_filename": self.output_filename,
            "content_type": self.content_type,
            "file_category": self.file_category,
            "metadata_removed_count": len(self.metadata_removed),
            "metadata_removed": self.metadata_removed,
            "c2pa_detected": self.c2pa_detected,
            "unicode_removed_count": self.unicode_removed_count,
            "output_size_bytes": len(self.output_bytes),
            "extra_details": self.extra_details,
        }


def _clean_output_name(filename: str) -> str:
    p = Path(filename)
    return f"{p.stem}_limpio{p.suffix}"


def _is_hidden_or_white_run(run: Any) -> bool:
    """Detecta texto oculto en Word (w:vanish o fuente blanca #FFFFFF usada como separador fantasma)."""
    rpr = run._r.find(f"{{{W_NS}}}rPr")
    if rpr is None:
        return False
    if rpr.find(f"{{{W_NS}}}vanish") is not None or rpr.find(f"{{{W_NS}}}webHidden") is not None:
        return True
    color = rpr.find(f"{{{W_NS}}}color")
    if color is not None:
        val = (color.attrib.get(f"{{{W_NS}}}val") or "").strip().upper()
        theme = (color.attrib.get(f"{{{W_NS}}}themeColor") or "").strip().lower()
        if val in {"FFFFFF", "FEFEFE", "FDFDFD"} or theme == "background1":
            # Solo purgar texto blanco si no esta sobre un sombreado oscuro (w:shd)
            shd = rpr.find(f"{{{W_NS}}}shd")
            fill = (shd.attrib.get(f"{{{W_NS}}}fill") or "").upper() if shd is not None else ""
            if not fill or fill in {"AUTO", "FFFFFF", "CLEAR"}:
                txt = (run.text or "").strip()
                # Trampa tipica de tesis: caracteres cortos blancos entre palabras ('i', '.', '-', etc.)
                if txt and len(txt) <= 3:
                    return True
    return False


def _scrub_hidden_white_runs(paragraph: Any) -> int:
    """Reemplaza runs blancos/ocultos cortos entre palabras por espacio limpio (ej. Physics[i blanco]Education -> Physics Education)."""
    cleaned = 0
    runs = paragraph.runs
    for idx, run in enumerate(runs):
        if run.text and _is_hidden_or_white_run(run):
            prev_txt = runs[idx - 1].text if idx > 0 else ""
            next_txt = runs[idx + 1].text if idx + 1 < len(runs) else ""
            needs_space = bool(prev_txt and not prev_txt.endswith(" ") and next_txt and not next_txt.startswith(" "))
            run.text = " " if needs_space else ""
            # Quitar propiedad de color blanco/vanish del run limpiado
            rpr = run._r.find(f"{{{W_NS}}}rPr")
            if rpr is not None:
                for tag in ("color", "vanish", "webHidden"):
                    node = rpr.find(f"{{{W_NS}}}{tag}")
                    if node is not None:
                        rpr.remove(node)
            cleaned += 1
    return cleaned


def _collect_table_paragraphs(table: Any, out: list[Any]) -> None:
    """Recorre recursivamente tablas y tablas anidadas sin duplicar celdas combinadas."""
    seen_cells: set[int] = set()
    for row in table.rows:
        for cell in row.cells:
            cell_id = id(cell._tc)
            if cell_id in seen_cells:
                continue
            seen_cells.add(cell_id)
            out.extend(cell.paragraphs)
            for nested_table in cell.tables:
                _collect_table_paragraphs(nested_table, out)


def _process_paragraph_runs(
    paragraph: Any,
    processor: TextProcessorFn,
    options: EngineOptions,
    *,
    strip_hidden_white: bool = True,
) -> tuple[str, str, int]:
    """Edita parrafos Word in-place preservando negritas/cursivas/estilos por run."""
    hidden_removed = _scrub_hidden_white_runs(paragraph) if strip_hidden_white else 0
    before = paragraph.text
    if not before or not before.strip():
        return "", "", hidden_removed

    runs = paragraph.runs
    if not runs:
        return before, before, hidden_removed

    # Si todos los runs tienen texto simple o solo hay 1 run, procesar en bloque y preservar estilo del primer run
    if len(runs) == 1:
        after = processor(runs[0].text, options)
        runs[0].text = after
        return before, after, hidden_removed

    # Multi-run: verificar si hay formatos distintos entre runs
    styles_set = {
        (r.bold, r.italic, r.underline, r.font.name, r.font.size)
        for r in runs
        if r.text
    }
    if len(styles_set) <= 1:
        # Formato uniforme en el parrafo: limpiar el texto completo para no cortar frases entre runs
        after = processor(before, options)
        runs[0].text = after
        for extra_run in runs[1:]:
            extra_run.text = ""
        return before, after, hidden_removed

    # Formato mixto (negritas/cursivas intercaladas): procesar run a run para preservar formato exacto
    for run in runs:
        if run.text and run.text.strip():
            leading = run.text[: len(run.text) - len(run.text.lstrip())]
            trailing = run.text[len(run.text.rstrip()) :]
            core = processor(run.text.strip(), options)
            run.text = f"{leading}{core}{trailing}"

    return before, paragraph.text, hidden_removed


def _sanitize_docx_package(raw_docx_bytes: bytes, metadata_mode: str = "strip") -> tuple[bytes, list[str], bool]:
    """Limpieza forense profunda del paquete OOXML (.docx): docProps, rsid, comentarios y C2PA en word/media/."""
    removed: list[str] = []
    had_c2pa = False
    drop_parts = {
        "docProps/custom.xml",
        "word/comments.xml",
        "word/commentsExtended.xml",
        "word/commentsIds.xml",
        "word/people.xml",
    }

    in_buf = io.BytesIO(raw_docx_bytes)
    out_buf = io.BytesIO()

    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout:
        present_names = set(zin.namelist())
        dropped_actual = present_names.intersection(drop_parts)
        for dp in sorted(dropped_actual):
            removed.append(f"OOXML part removed: {dp}")

        for item in zin.infolist():
            name = item.filename
            if name in drop_parts:
                continue

            data = zin.read(name)

            # 1. Limpiar docProps/core.xml
            if name == "docProps/core.xml":
                try:
                    root = etree.fromstring(data)
                    for child in list(root):
                        tag_local = etree.QName(child).localname
                        if child.text and child.text.strip():
                            removed.append(f"DOCX core.{tag_local}: '{child.text.strip()[:40]}'")
                        if metadata_mode == "neutralize" and tag_local in {"created", "modified"}:
                            child.text = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        elif metadata_mode == "neutralize" and tag_local == "revision":
                            child.text = "1"
                        else:
                            root.remove(child)
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
                except Exception:
                    pass

            # 2. Limpiar docProps/app.xml respetando estrictamente el esquema XSD de OOXML (Word 16+)
            elif name == "docProps/app.xml":
                try:
                    root = etree.fromstring(data)
                    for child in list(root):
                        tag_local = etree.QName(child).localname
                        if tag_local == "TotalTime":
                            if child.text and child.text.strip() and child.text.strip() != "0":
                                removed.append(f"DOCX app.TotalTime: '{child.text.strip()}'")
                            child.text = "0"
                        elif tag_local == "AppVersion":
                            if child.text and child.text.strip():
                                removed.append(f"DOCX app.AppVersion: '{child.text.strip()[:40]}'")
                            root.remove(child)
                        elif tag_local in {"Application", "Company", "Manager", "Template", "HyperlinkBase"}:
                            if child.text and child.text.strip():
                                removed.append(f"DOCX app.{tag_local}: '{child.text.strip()[:40]}'")
                            child.text = "Document" if (metadata_mode == "neutralize" and tag_local == "Application") else ""
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
                except Exception:
                    pass

            # 3. Limpiar huellas de sesion w:rsid* en document.xml, settings.xml, footnotes.xml y endnotes.xml
            elif name in {"word/document.xml", "word/settings.xml", "word/footnotes.xml", "word/endnotes.xml"}:
                try:
                    root = etree.fromstring(data)
                    rsid_count = 0
                    for elem in root.iter():
                        for attr in list(elem.attrib.keys()):
                            if attr in RSID_ATTRS or attr.endswith("}rsid") or attr.startswith(f"{{{W_NS}}}rsid"):
                                del elem.attrib[attr]
                                rsid_count += 1
                    if name == "word/settings.xml":
                        for rsids_node in root.findall(f".//{{{W_NS}}}rsids"):
                            parent = rsids_node.getparent()
                            if parent is not None:
                                parent.remove(rsids_node)
                                rsid_count += 1
                    if rsid_count:
                        removed.append(f"Word revision session IDs (w:rsid*): {rsid_count} atributos en {name}")
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
                except Exception:
                    pass

            # 4. Limpiar referencias rotas en [Content_Types].xml y _rels si eliminamos partes
            elif name == "[Content_Types].xml" and dropped_actual:
                try:
                    root = etree.fromstring(data)
                    for override in list(root):
                        part_name = (override.attrib.get("PartName") or "").lstrip("/")
                        if part_name in dropped_actual:
                            root.remove(override)
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
                except Exception:
                    pass

            elif name.endswith(".rels") and dropped_actual:
                try:
                    root = etree.fromstring(data)
                    dropped_basenames = {posixpath.basename(dp) for dp in dropped_actual}
                    for rel in list(root):
                        target = (rel.attrib.get("Target") or "").lstrip("/")
                        if target in dropped_actual or posixpath.basename(target) in dropped_basenames:
                            root.remove(rel)
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
                except Exception:
                    pass

            # 5. Purgar C2PA/JUMBF/EXIF/XMP en imagenes embebidas dentro de word/media/
            elif name.startswith("word/media/") and Path(name).suffix.lower() in IMAGE_EXTENSIONS:
                media_res = scrub_image_bytes(data, name)
                if media_res.removed_items:
                    data = media_res.cleaned_bytes
                    if media_res.had_c2pa:
                        had_c2pa = True
                    for item_desc in media_res.removed_items:
                        removed.append(f"Embedded {name}: {item_desc}")

            # Preservar marca temporal limpia en el ZIP
            clean_info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            clean_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(clean_info, data)

    return out_buf.getvalue(), removed, had_c2pa


def process_docx_bytes(
    raw_bytes: bytes,
    filename: str,
    processor: TextProcessorFn,
    options: EngineOptions,
    *,
    metadata_mode: str = "strip",
    strip_hidden_white: bool = True,
    progress_cb: ProgressCb | None = None,
) -> FileProcessResult:
    if progress_cb:
        progress_cb(10, "Abriendo documento Word (.docx) en memoria...")
    doc = Document(io.BytesIO(raw_bytes))
    before_chunks: list[str] = []
    after_chunks: list[str] = []

    all_paragraphs: list[Any] = list(doc.paragraphs)
    for table in doc.tables:
        _collect_table_paragraphs(table, all_paragraphs)
    for section in doc.sections:
        for hdr_ftr in (
            section.header,
            section.first_page_header,
            section.even_page_header,
            section.footer,
            section.first_page_footer,
            section.even_page_footer,
        ):
            all_paragraphs.extend(hdr_ftr.paragraphs)
            for t in hdr_ftr.tables:
                _collect_table_paragraphs(t, all_paragraphs)

    total_p = max(1, len(all_paragraphs))
    step_report = max(1, total_p // 25)
    total_hidden_white = 0

    for idx, p in enumerate(all_paragraphs, start=1):
        b, a, h_cnt = _process_paragraph_runs(p, processor, options, strip_hidden_white=strip_hidden_white)
        total_hidden_white += h_cnt
        if b:
            before_chunks.append(b)
            after_chunks.append(a)
        if progress_cb and (idx == 1 or idx % step_report == 0 or idx == total_p):
            pct = 12 + int((idx / total_p) * 38)  # 12% -> 50%
            progress_cb(pct, f"Limpiando 100% de párrafos y tablas Word ({idx}/{total_p})...")

    if progress_cb:
        progress_cb(53, "Purgando metadatos XML (docProps, w:rsid*, notas) e imágenes C2PA...")

    intermediate = io.BytesIO()
    doc.save(intermediate)
    cleaned_docx, removed_meta, had_c2pa = _sanitize_docx_package(
        intermediate.getvalue(),
        metadata_mode=metadata_mode,
    )
    if total_hidden_white > 0:
        removed_meta.insert(0, f"Texto oculto / color blanco (#FFFFFF o vanish) limpiado en Word: {total_hidden_white} fragmentos")

    if progress_cb:
        progress_cb(64, "Documento Word limpio empaquetado. Calculando métricas forenses...")

    before_text = "\n".join(before_chunks)
    after_text = "\n".join(after_chunks)
    uni_count = scrub_unicode(before_text).total_removed_or_normalized

    return FileProcessResult(
        filename=filename,
        output_filename=_clean_output_name(filename),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        output_bytes=cleaned_docx,
        file_category="docx",
        metadata_removed=removed_meta,
        c2pa_detected=had_c2pa,
        unicode_removed_count=uni_count,
        extracted_before_text=before_text,
        extracted_after_text=after_text,
        extra_details={
            "paragraphs_processed": len(before_chunks),
            "total_paragraph_nodes": total_p,
            "hidden_white_runs_cleaned": total_hidden_white,
            "metadata_mode": metadata_mode,
        },
    )


def process_pdf_bytes(
    raw_bytes: bytes,
    filename: str,
    processor: TextProcessorFn,
    options: EngineOptions,
    *,
    metadata_mode: str = "strip",
    progress_cb: ProgressCb | None = None,
) -> FileProcessResult:
    """Limpia metadatos /Info, XMP /Metadata y firmas C2PA en PDF preservando paginas intactas."""
    if progress_cb:
        progress_cb(12, "Leyendo páginas y metadatos XMP del PDF...")
    reader = PdfReader(io.BytesIO(raw_bytes))
    writer = PdfWriter()
    removed: list[str] = []
    had_c2pa = b"c2pa" in raw_bytes.lower() or b"jumb" in raw_bytes.lower()

    if reader.metadata:
        for k, v in reader.metadata.items():
            if v:
                removed.append(f"PDF {k}: '{str(v)[:60]}'")

    if "/Metadata" in reader.trailer.get("/Root", {}):
        removed.append("PDF XMP /Metadata stream removed")

    extracted_pages: list[str] = []
    total_pages = max(1, len(reader.pages))
    for idx, page in enumerate(reader.pages, start=1):
        try:
            txt = page.extract_text() or ""
            if txt.strip():
                extracted_pages.append(txt)
        except Exception:
            pass
        writer.add_page(page)
        if progress_cb and (idx == 1 or idx % max(1, total_pages // 15) == 0 or idx == total_pages):
            progress_cb(15 + int((idx / total_pages) * 40), f"Purgando y extrayendo páginas PDF ({idx}/{total_pages})...")

    if metadata_mode == "neutralize":
        writer.add_metadata({"/Producer": "PDF Document", "/Creator": "Document Editor"})
    else:
        writer.add_metadata({})

    # Garantizar eliminacion de /Metadata XMP en el catalogo raiz del PDF generado
    if "/Metadata" in writer._root_object:
        del writer._root_object["/Metadata"]

    out_buf = io.BytesIO()
    writer.write(out_buf)
    cleaned_pdf = out_buf.getvalue()

    before_text = "\n\n".join(extracted_pages)
    after_text = processor(before_text, options) if before_text.strip() else ""
    uni_count = scrub_unicode(before_text).total_removed_or_normalized if before_text else 0

    return FileProcessResult(
        filename=filename,
        output_filename=_clean_output_name(filename),
        content_type="application/pdf",
        output_bytes=cleaned_pdf,
        file_category="pdf",
        metadata_removed=removed,
        c2pa_detected=had_c2pa,
        unicode_removed_count=uni_count,
        extracted_before_text=before_text,
        extracted_after_text=after_text,
        extra_details={
            "pages": len(reader.pages),
            "note": "El PDF descargado conserva maquetacion 100% intacta con metadatos/XMP purgados; el texto limpio tambien se devuelve para copia o exportacion.",
        },
    )


def process_text_or_code_bytes(
    raw_bytes: bytes,
    filename: str,
    processor: TextProcessorFn,
    options: EngineOptions,
) -> FileProcessResult:
    ext = Path(filename).suffix.lower()
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    uni_before = scrub_unicode(raw_text)

    if ext in CODE_EXTENSIONS:
        # Primero purgar Unicode invisible/Trojan Source en todo el codigo (sin alterar comillas del codigo!)
        code_uni = scrub_unicode(
            raw_text,
            strip_invisible=options.strip_unicode,
            normalize_spaces=True,
            normalize_homoglyphs=False,  # evitar tocar strings literales multilenguaje
            normalize_typography=False,
            smooth_em_dashes=False,
        )
        cleaned_code, comments_touched = transform_source_code_comments(code_uni.cleaned_text, ext, options)
        return FileProcessResult(
            filename=filename,
            output_filename=_clean_output_name(filename),
            content_type="text/plain; charset=utf-8",
            output_bytes=cleaned_code.encode("utf-8"),
            file_category="code",
            metadata_removed=[f"Unicode invisible/Trojan Source purgado: {code_uni.total_removed_or_normalized}"]
            if code_uni.total_removed_or_normalized
            else [],
            c2pa_detected=False,
            unicode_removed_count=code_uni.total_removed_or_normalized,
            extracted_before_text=raw_text,
            extracted_after_text=cleaned_code,
            extra_details={"comments_modified": comments_touched, "extension": ext},
        )

    # Texto plano, Markdown o LaTeX
    local_opts = EngineOptions(
        **{
            **options.__dict__,
            "is_latex": options.is_latex or (ext == ".tex"),
        }
    )
    cleaned_text = processor(raw_text, local_opts)
    return FileProcessResult(
        filename=filename,
        output_filename=_clean_output_name(filename),
        content_type="text/plain; charset=utf-8",
        output_bytes=cleaned_text.encode("utf-8"),
        file_category="latex" if ext == ".tex" else "text",
        metadata_removed=[],
        c2pa_detected=False,
        unicode_removed_count=uni_before.total_removed_or_normalized,
        extracted_before_text=raw_text,
        extracted_after_text=cleaned_text,
        extra_details={"extension": ext},
    )


def process_zip_bytes(
    raw_bytes: bytes,
    filename: str,
    processor: TextProcessorFn,
    options: EngineOptions,
    *,
    metadata_mode: str = "strip",
    progress_cb: ProgressCb | None = None,
) -> FileProcessResult:
    """Procesa lotes .zip en memoria con proteccion anti Zip-Slip y reporte forense incluido."""
    in_buf = io.BytesIO(raw_bytes)
    out_buf = io.BytesIO()
    manifest_entries: list[dict[str, Any]] = []
    all_removed: list[str] = []
    total_unicode = 0
    any_c2pa = False
    before_texts: list[str] = []
    after_texts: list[str] = []

    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout:
        members = [m for m in zin.infolist() if not m.is_dir()]
        total_members = max(1, len(members))
        for idx, member in enumerate(members, start=1):
            if progress_cb:
                progress_cb(12 + int((idx / total_members) * 50), f"Procesando archivo {idx}/{total_members} del ZIP ({member.filename})...")
            # Proteccion Zip-Slip: normalizar ruta y rechazar traversal
            norm_path = posixpath.normpath(member.filename.replace("\\", "/")).lstrip("/")
            if norm_path.startswith("../") or norm_path == ".." or "/../" in norm_path:
                continue

            member_bytes = zin.read(member.filename)
            ext = Path(norm_path).suffix.lower()

            if ext in {".docx", ".pdf"} or ext in IMAGE_EXTENSIONS or ext in CODE_EXTENSIONS or ext in TEXT_EXTENSIONS:
                sub_res = process_file_bytes(
                    member_bytes,
                    norm_path,
                    processor,
                    options,
                    metadata_mode=metadata_mode,
                )
                out_bytes = sub_res.output_bytes
                manifest_entries.append(sub_res.summary_dict())
                all_removed.extend([f"{norm_path}: {m}" for m in sub_res.metadata_removed])
                total_unicode += sub_res.unicode_removed_count
                any_c2pa = any_c2pa or sub_res.c2pa_detected
                if sub_res.extracted_before_text:
                    before_texts.append(sub_res.extracted_before_text)
                    after_texts.append(sub_res.extracted_after_text)
            else:
                out_bytes = member_bytes
                manifest_entries.append({"filename": norm_path, "status": "copied_unchanged"})

            clean_info = zipfile.ZipInfo(norm_path, date_time=(2026, 1, 1, 0, 0, 0))
            clean_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(clean_info, out_bytes)

        report_json = json.dumps(
            {
                "engine": "PurgaLocal Studio",
                "files_processed": len(manifest_entries),
                "total_unicode_purged": total_unicode,
                "c2pa_detected": any_c2pa,
                "files": manifest_entries,
            },
            indent=2,
            ensure_ascii=False,
        ).encode("utf-8")
        rep_info = zipfile.ZipInfo("purgalocal_reporte.json", date_time=(2026, 1, 1, 0, 0, 0))
        rep_info.compress_type = zipfile.ZIP_DEFLATED
        zout.writestr(rep_info, report_json)

    return FileProcessResult(
        filename=filename,
        output_filename=_clean_output_name(filename),
        content_type="application/zip",
        output_bytes=out_buf.getvalue(),
        file_category="zip",
        metadata_removed=all_removed[:50],
        c2pa_detected=any_c2pa,
        unicode_removed_count=total_unicode,
        extracted_before_text="\n\n".join(before_texts)[:12000],
        extracted_after_text="\n\n".join(after_texts)[:12000],
        extra_details={"files_in_archive": len(manifest_entries), "manifest": manifest_entries},
    )


def process_file_bytes(
    raw_bytes: bytes,
    filename: str,
    processor: TextProcessorFn,
    options: EngineOptions,
    *,
    metadata_mode: str = "strip",
    strip_hidden_white: bool = True,
    progress_cb: ProgressCb | None = None,
) -> FileProcessResult:
    """Enrutador principal de archivos por extension."""
    ext = Path(filename).suffix.lower()

    if ext == ".docx":
        return process_docx_bytes(
            raw_bytes,
            filename,
            processor,
            options,
            metadata_mode=metadata_mode,
            strip_hidden_white=strip_hidden_white,
            progress_cb=progress_cb,
        )
    if ext == ".pdf":
        return process_pdf_bytes(raw_bytes, filename, processor, options, metadata_mode=metadata_mode, progress_cb=progress_cb)
    if ext in IMAGE_EXTENSIONS:
        if progress_cb:
            progress_cb(35, "Purgando chunks C2PA/JUMBF, EXIF, XMP y prompts IA de la imagen...")
        media_res = scrub_image_bytes(raw_bytes, filename)
        if progress_cb:
            progress_cb(85, "Imagen limpia sin pérdida de calidad lista.")
        mime_map = {
            "PNG": "image/png",
            "JPEG": "image/jpeg",
            "WEBP": "image/webp",
            "GIF": "image/gif",
            "BMP": "image/bmp",
        }
        return FileProcessResult(
            filename=filename,
            output_filename=_clean_output_name(filename),
            content_type=mime_map.get(media_res.format_detected, "application/octet-stream"),
            output_bytes=media_res.cleaned_bytes,
            file_category="image",
            metadata_removed=media_res.removed_items,
            c2pa_detected=media_res.had_c2pa,
            unicode_removed_count=0,
            extra_details=media_res.to_dict(),
        )
    if ext == ".zip":
        return process_zip_bytes(raw_bytes, filename, processor, options, metadata_mode=metadata_mode, progress_cb=progress_cb)

    if progress_cb:
        progress_cb(30, "Limpiando Unicode oculto y reestructurando texto/código...")
    res = process_text_or_code_bytes(raw_bytes, filename, processor, options)
    if progress_cb:
        progress_cb(65, "Archivo procesado. Calculando auditoría...")
    return res
