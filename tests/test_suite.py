"""Suite integral de pruebas automatizadas para las 5 capas de PurgaLocal Studio."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib

from docx import Document
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter

from humanizer_local.core.metadata_media import scrub_image_bytes
from humanizer_local.core.pipeline import process_file_full, process_text_full
from humanizer_local.core.text_engine import EngineOptions
from humanizer_local.core.unicode_forensics import scrub_unicode
from humanizer_local.web.app import app


def _make_png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _create_png_with_c2pa_and_prompt() -> bytes:
    """Genera un PNG valido en memoria con chunks reales caBX (C2PA) y tEXt (AI prompt)."""
    img = Image.new("RGB", (16, 16), color=(20, 120, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    base = buf.getvalue()
    # Insertar chunks caBX y tEXt justo antes de IEND (ultimos 12 bytes)
    iend_pos = base.rfind(b"IEND") - 4
    cabx = _make_png_chunk(b"caBX", b"jumb\x00\x00c2pa.claim.generator=TestAI")
    prompt_chunk = _make_png_chunk(b"tEXt", b"parameters\x00Steps: 30, Sampler: Euler, Model: SDXL")
    return base[:iend_pos] + cabx + prompt_chunk + base[iend_pos:]


def test_layer1_unicode_forensics_preserves_emoji_zwj_and_strips_hidden() -> None:
    # Incluye ZWSP, ZWNJ, Unicode Tag stego, Bidi override, espacio NBSP, homoglifo cirilico 'о' (U+043E)
    # y un emoji compuesto legitimo con ZWJ (👨‍👩‍👧)
    dirty = (
        "Hola\u200B mund\u043E\u200C!\u202E "
        "\U000E0041\U000E0049"
        "Familia: \U0001F468\u200D\U0001F469\u200D\U0001F467 "
        "prueba\u00A0con\u2014guion."
    )
    report = scrub_unicode(dirty)

    assert "\u200B" not in report.cleaned_text
    assert "\u200C" not in report.cleaned_text
    assert "\u202E" not in report.cleaned_text
    assert "\U000E0041" not in report.cleaned_text
    assert "\u043E" not in report.cleaned_text
    assert "mundo" in report.cleaned_text
    # Emoji ZWJ compuesto preservado intacto
    assert "\U0001F468\u200D\U0001F469\u200D\U0001F467" in report.cleaned_text
    assert report.total_removed_or_normalized >= 7
    assert report.counts_by_category.get("unicode_tag_stego", 0) == 2
    assert report.counts_by_category.get("bidi_control", 0) == 1
    assert report.counts_by_category.get("homoglyph", 0) == 1


def test_layer2_image_c2pa_and_prompt_stripping_lossless() -> None:
    dirty_png = _create_png_with_c2pa_and_prompt()
    assert b"caBX" in dirty_png
    assert b"c2pa.claim" in dirty_png

    res = scrub_image_bytes(dirty_png, "render.png")
    assert res.had_c2pa is True
    assert len(res.removed_items) >= 2
    assert b"caBX" not in res.cleaned_bytes
    assert b"c2pa.claim" not in res.cleaned_bytes
    assert b"parameters" not in res.cleaned_bytes
    # Validar que la imagen limpia sigue siendo 100% legible por Pillow
    with Image.open(io.BytesIO(res.cleaned_bytes)) as img:
        assert img.size == (16, 16)


def test_layer2_docx_in_place_metadata_and_embedded_c2pa_purge() -> None:
    doc = Document()
    doc.core_properties.author = "ChatGPT Export Bot"
    doc.core_properties.comments = "Generated automatically"
    p = doc.add_paragraph()
    r1 = p.add_run("En el acelerado mundo actual, ")
    r1.bold = True
    p.add_run("la inteligencia\u200B artificial desempeña un papel fundamental en el análisis.")
    # Incrustar imagen con C2PA dentro del DOCX
    png_bytes = _create_png_with_c2pa_and_prompt()
    doc.add_picture(io.BytesIO(png_bytes))

    buf = io.BytesIO()
    doc.save(buf)

    file_res, report = process_file_full(buf.getvalue(), "tesis.docx", EngineOptions(language="es", intensity=80, seed=42))
    assert file_res.c2pa_detected is True
    assert file_res.unicode_removed_count >= 1
    assert any("ChatGPT Export Bot" in m for m in file_res.metadata_removed)

    # Verificar el .docx limpio resultante
    clean_doc = Document(io.BytesIO(file_res.output_bytes))
    assert clean_doc.core_properties.author == ""
    full_clean_text = "\n".join(par.text for par in clean_doc.paragraphs)
    assert "\u200B" not in full_clean_text
    assert "desempeña un papel fundamental" not in full_clean_text
    # Verificar que la imagen dentro de word/media/ ya no contiene caBX/c2pa
    with zipfile.ZipFile(io.BytesIO(file_res.output_bytes), "r") as zf:
        media_files = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media_files) == 1
        assert b"caBX" not in zf.read(media_files[0])
    assert report["before_metrics"]["ai_slop_hits"] > report["after_metrics"]["ai_slop_hits"]


def test_layer2_pdf_metadata_scrubbing() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_metadata({"/Author": "AI Generator", "/Producer": "SecretTool 9.0"})
    buf = io.BytesIO()
    writer.write(buf)

    file_res, _ = process_file_full(buf.getvalue(), "paper.pdf", EngineOptions(language="es"))
    assert len(file_res.metadata_removed) >= 2
    reader = PdfReader(io.BytesIO(file_res.output_bytes))
    assert not (reader.metadata and reader.metadata.get("/Author"))


def test_layer3_latex_masking_and_zero_expansion_and_code_comments() -> None:
    latex = (
        r"In conclusion, it is important to delve into the equation $E = mc^2$ "
        r"as proven in \cite{einstein1905} with PyTorch."
    )
    res = process_text_full(
        latex,
        EngineOptions(
            language="en",
            intensity=85,
            is_latex=True,
            protected_terms=["PyTorch"],
            zero_expansion=True,
            seed=7,
        ),
    )
    cleaned = res["cleaned_text"]
    assert "$E = mc^2$" in cleaned
    assert r"\cite{einstein1905}" in cleaned
    assert "PyTorch" in cleaned
    assert "delve into" not in cleaned.lower()
    # Verificar que en modo cero expansion no agrega palabras
    assert res["deltas"]["word_delta"] <= 0

    # Codigo fuente: solo limpia comentarios, logica y strings 100% intactos
    py_code = (
        "# In conclusion, this function plays a pivotal role in processing data\n"
        'msg = "delve into this literal string"\n'
        "def add(a, b):\n"
        "    return a + b\n"
    )
    code_res, _ = process_file_full(py_code.encode("utf-8"), "script.py", EngineOptions(language="en", intensity=90, seed=1))
    out_code = code_res.output_bytes.decode("utf-8")
    assert 'msg = "delve into this literal string"' in out_code
    assert "return a + b" in out_code
    assert "plays a pivotal role" not in out_code


def test_layer2_zip_batch_and_fastapi_endpoints() -> None:
    # Crear ZIP con un archivo .txt y una imagen con C2PA
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("docs/ensayo.txt", "En conclusión,\u200B cabe destacar que esto desempeña un papel fundamental.")
        zf.writestr("img/foto.png", _create_png_with_c2pa_and_prompt())

    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["local_only"] is True
    assert health.json()["external_servers"] == 0

    txt_resp = client.post(
        "/api/process/text",
        json={
            "text": "En el acelerado mundo actual,\u200B cabe destacar que la ciencia desempeña un papel fundamental.",
            "language": "es",
            "intensity": 80,
        },
    )
    assert txt_resp.status_code == 200
    body = txt_resp.json()
    assert body["deltas"]["unicode_purged"] >= 1
    assert body["deltas"]["slop_delta"] < 0
    assert body["deltas"]["risk_delta"] < 0

    zip_resp = client.post(
        "/api/process/file",
        files={"file": ("lote.zip", zbuf.getvalue(), "application/zip")},
        data={"language": "es", "intensity": "75"},
    )
    assert zip_resp.status_code == 200
    zjson = zip_resp.json()
    assert zjson["file"]["c2pa_detected"] is True
    assert zjson["file"]["unicode_removed_count"] >= 1


def test_mcp_streamable_http_endpoint_initialize_list_and_call() -> None:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    with TestClient(app) as client:
        init = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
        )
        assert init.status_code == 200
        init_data = init.json()
        assert init_data["result"]["serverInfo"]["name"] == "purgalocal-studio"

        listed = client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        assert listed.status_code == 200
        tool_names = {t["name"] for t in listed.json()["result"]["tools"]}
        assert {"clean_text", "audit_text", "scrub_unicode_text", "detect_ai_neural", "system_status"}.issubset(tool_names)
        # En HTTP remoto las herramientas de rutas locales deben estar desactivadas por seguridad
        assert "clean_local_file" not in tool_names

        called = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "clean_text",
                    "arguments": {
                        "text": "En el acelerado mundo actual,\u200B cabe destacar que esto desempeña un papel fundamental.",
                        "language": "es",
                        "intensity": 80,
                    },
                },
            },
        )
        assert called.status_code == 200
        result_text = called.json()["result"]["content"][0]["text"]
        import json as _json
        payload = _json.loads(result_text)
        assert "desempeña un papel fundamental" not in payload["cleaned_text"]
        assert "\u200B" not in payload["cleaned_text"]
        assert payload["deltas"]["unicode_purged"] >= 1


def test_async_file_job_progress_white_text_and_streaming_docx_pdf_download() -> None:
    import time as _time
    from docx.shared import RGBColor

    doc = Document()
    doc.core_properties.author = "Autor Tesis"
    p_white = doc.add_paragraph()
    p_white.add_run("software educativo Physics")
    r_white = p_white.add_run("i")
    r_white.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    p_white.add_run("Education Technology")

    for idx in range(15):
        doc.add_paragraph(f"Párrafo {idx}: En el acelerado mundo actual,\u200B cabe destacar que la física desempeña un papel fundamental.")
    buf = io.BytesIO()
    doc.save(buf)

    with TestClient(app) as client:
        start = client.post(
            "/api/jobs/file",
            files={"file": ("tesis_prueba.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            data={"language": "es", "intensity": "70", "strip_hidden_white": "true", "use_neural": "false"},
        )
        assert start.status_code == 200
        job_id = start.json()["job_id"]

        final_job = None
        for _ in range(40):
            poll = client.get(f"/api/jobs/{job_id}")
            assert poll.status_code == 200
            final_job = poll.json()
            if final_job["status"] in ("done", "failed"):
                break
            _time.sleep(0.05)

        assert final_job is not None
        assert final_job["status"] == "done"
        assert final_job["progress_pct"] == 100
        res = final_job["result"]
        assert res["file"]["unicode_removed_count"] >= 15
        assert res["file"]["extra_details"]["hidden_white_runs_cleaned"] == 1
        assert "Physics Education Technology" in res["cleaned_text_preview"]

        # Descarga streaming Word (.docx)
        dl_docx = client.get(res["download"]["docx_url"])
        assert dl_docx.status_code == 200
        assert len(dl_docx.content) > 5000

        # Descarga streaming PDF (.pdf) via Microsoft Word COM / LibreOffice si esta disponible
        if res["download"]["can_export_pdf"]:
            dl_pdf = client.get(res["download"]["pdf_url"])
            assert dl_pdf.status_code == 200
            assert dl_pdf.content.startswith(b"%PDF")
            pdf_reader = PdfReader(io.BytesIO(dl_pdf.content))
            assert len(pdf_reader.pages) >= 1
            assert not (pdf_reader.metadata and pdf_reader.metadata.get("/Author"))

        # Descarga de informes forenses (HTML imprimible y JSON)
        rep_html = client.get(res["download"]["report_html_url"])
        assert rep_html.status_code == 200
        assert "Informe Forense" in rep_html.text
        assert "window.print()" in rep_html.text

        rep_json = client.get(res["download"]["report_json_url"])
        assert rep_json.status_code == 200
        rep_data = rep_json.json()
        assert rep_data["file"]["filename"] == "tesis_prueba.docx"
        assert "generated_at" in rep_data

        # Exportacion de informe desde el editor de texto (incluyendo validacion de clave calibrated_ai_pct y semaforo Turnitin)
        rep_ready = {
            **rep_data,
            "after_metrics": {**(rep_data.get("after_metrics") or {}), "uniformity_risk_score": 12.0, "ai_slop_hits": 0, "unicode_artifacts_count": 0},
            "neural": {
                "available": True,
                "model": "gpttrace-150m",
                "sampling_note": "Muestra estratificada de prueba.",
                "before": {"calibrated_ai_pct": 39.0, "verdict": "Probable Humano", "sentence_mean_ai_pct": 95.3, "flagged_sentences": 3, "total_sentences": 10},
                "after": {"calibrated_ai_pct": 18.5, "verdict": "Probable Humano", "sentence_mean_ai_pct": 42.1, "flagged_sentences": 1, "total_sentences": 10, "sentences": []},
            },
        }
        rep_ready.pop("readiness", None)
        txt_rep = client.post("/api/report/export?format=html", json=rep_ready)
        assert txt_rep.status_code == 200
        assert "39.0% → 18.5%" in txt_rep.text
        assert "0% → 0%" not in txt_rep.text
        assert "Referencia Turnitin" in txt_rep.text
        assert "LISTO PARA REVISIÓN FINAL" in txt_rep.text

        rep_review = {
            **rep_ready,
            "neural": {
                **rep_ready["neural"],
                "after": {**rep_ready["neural"]["after"], "calibrated_ai_pct": 36.7},
            },
        }
        txt_rep_review = client.post("/api/report/export?format=html", json=rep_review)
        assert txt_rep_review.status_code == 200
        assert "39.0% → 36.7%" in txt_rep_review.text
        assert "REVISIÓN FOCALIZADA" in txt_rep_review.text
        assert "NO necesitas repetir la pasada automática" in txt_rep_review.text
