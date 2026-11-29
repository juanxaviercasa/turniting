"""Orquestador unificado de las 5 capas de PurgaLocal Studio."""

from __future__ import annotations

import time
from typing import Any, Callable

from humanizer_local.core.aidetect_client import compare_texts_neural
from humanizer_local.core.doc_processor import FileProcessResult, process_file_bytes
from humanizer_local.core.ollama_client import rewrite_with_local_ollama
from humanizer_local.core.readiness import evaluate_academic_readiness
from humanizer_local.core.stylometry import analyze_text, build_word_diff
from humanizer_local.core.text_engine import EngineOptions, transform_text_deterministic
from humanizer_local.core.unicode_forensics import scrub_unicode

ProgressCb = Callable[[int, str], None]


def run_text_pipeline_core(text: str, options: EngineOptions) -> tuple[str, dict[str, Any]]:
    """Ejecuta Capas 1 -> 3/4A -> (4B opcional Ollama) -> 1 (verificacion post-limpieza)."""
    # Capa 1: Purga forense de Unicode invisible, homoglifos y tipografia LLM
    uni_report = scrub_unicode(
        text,
        strip_invisible=options.strip_unicode,
        normalize_spaces=options.strip_unicode,
        normalize_homoglyphs=options.strip_unicode,
        normalize_typography=options.normalize_typography,
        smooth_em_dashes=options.smooth_em_dashes,
    )
    working = uni_report.cleaned_text

    # Capas 3 & 4A: Motor deterministico bilingue (0% IA)
    det_result = transform_text_deterministic(working, options)
    working = det_result.transformed_text

    # Capa 4B opcional: Ollama 100% local (solo si el usuario lo activa explicitamente)
    ollama_info: dict[str, Any] = {"used": False}
    if options.use_ollama:
        try:
            working, ollama_info = rewrite_with_local_ollama(
                working,
                language=det_result.detected_language,
                model=options.ollama_model,
                protected_terms=options.protected_terms,
                is_latex=options.is_latex,
                zero_expansion=options.zero_expansion,
            )
            # Pasada deterministica de seguridad tras Ollama para asegurar 0 marcas nuevas
            if ollama_info.get("used"):
                post_uni = scrub_unicode(
                    working,
                    strip_invisible=True,
                    normalize_spaces=True,
                    normalize_homoglyphs=True,
                    normalize_typography=options.normalize_typography,
                    smooth_em_dashes=options.smooth_em_dashes,
                )
                working = post_uni.cleaned_text
        except Exception as exc:
            ollama_info = {
                "used": False,
                "error": f"Ollama local no disponible ({exc}); se aplico salida deterministica.",
            }

    return working, {
        "unicode": uni_report.to_dict(),
        "deterministic": det_result.to_dict(),
        "ollama": ollama_info,
    }


def process_text_full(
    text: str,
    options: EngineOptions,
    *,
    use_neural: bool = False,
    neural_model: str | None = None,
) -> dict[str, Any]:
    """Ejecuta el pipeline completo y genera reporte forense Antes vs. Despues."""
    t0 = time.perf_counter()
    before_metrics = analyze_text(text, options.language)
    cleaned_text, stages = run_text_pipeline_core(text, options)
    after_metrics = analyze_text(cleaned_text, before_metrics.language)
    diff_segments = build_word_diff(text, cleaned_text)

    neural_report: dict[str, Any] | None = None
    if use_neural:
        try:
            neural_report = compare_texts_neural(text, cleaned_text, model=neural_model)
        except Exception as exc:
            neural_report = {
                "available": False,
                "error": f"Detector neuronal local no disponible ({exc}).",
            }

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    bm_dict = before_metrics.to_dict()
    am_dict = after_metrics.to_dict()
    readiness = evaluate_academic_readiness(
        before_metrics=bm_dict,
        after_metrics=am_dict,
        neural=neural_report,
    )

    return {
        "cleaned_text": cleaned_text,
        "elapsed_ms": elapsed_ms,
        "language": before_metrics.language,
        "before_metrics": bm_dict,
        "after_metrics": am_dict,
        "deltas": {
            "word_delta": after_metrics.word_count - before_metrics.word_count,
            "risk_delta": round(after_metrics.uniformity_risk_score - before_metrics.uniformity_risk_score, 1),
            "slop_delta": after_metrics.ai_slop_hits - before_metrics.ai_slop_hits,
            "unicode_purged": stages["unicode"]["total_removed_or_normalized"],
            "burstiness_cv_delta": round(after_metrics.burstiness_cv - before_metrics.burstiness_cv, 3),
            "zippy_ratio_delta": round(after_metrics.zippy_lzma_ratio - before_metrics.zippy_lzma_ratio, 4),
        },
        "stages": stages,
        "neural": neural_report,
        "readiness": readiness,
        "diff": diff_segments,
    }


def process_file_full(
    raw_bytes: bytes,
    filename: str,
    options: EngineOptions,
    *,
    metadata_mode: str = "strip",
    strip_hidden_white: bool = True,
    use_neural: bool = False,
    neural_model: str | None = None,
    neural_full_doc: bool = False,
    progress_cb: ProgressCb | None = None,
) -> tuple[FileProcessResult, dict[str, Any]]:
    """Procesa cualquier archivo soportado y genera su auditoria estilometrica + forense + neuronal."""
    t0 = time.perf_counter()

    if progress_cb:
        progress_cb(6, f"Validando {filename} ({len(raw_bytes) / 1024:.1f} KB)...")

    def _run_text(txt: str, opts: EngineOptions) -> str:
        cleaned, _ = run_text_pipeline_core(txt, opts)
        return cleaned

    file_res = process_file_bytes(
        raw_bytes,
        filename,
        _run_text,
        options,
        metadata_mode=metadata_mode,
        strip_hidden_white=strip_hidden_white,
        progress_cb=progress_cb,
    )

    if progress_cb:
        progress_cb(68, "Calculando auditoría estilométrica (ZipPy, burstiness, MATTR)...")

    before_m = analyze_text(file_res.extracted_before_text, options.language).to_dict() if file_res.extracted_before_text.strip() else None
    after_m = analyze_text(file_res.extracted_after_text, options.language).to_dict() if file_res.extracted_after_text.strip() else None

    neural_report: dict[str, Any] | None = None
    if use_neural and file_res.extracted_before_text.strip() and file_res.extracted_after_text.strip():
        if progress_cb:
            progress_cb(72, "Iniciando Detector Neuronal local (ai-detect)...")
        try:
            neural_report = compare_texts_neural(
                file_res.extracted_before_text,
                file_res.extracted_after_text,
                model=neural_model,
                full_document=neural_full_doc,
                progress_cb=progress_cb,
            )
        except Exception as exc:
            neural_report = {
                "available": False,
                "error": f"Detector neuronal local no disponible ({exc}).",
            }
    elif progress_cb:
        progress_cb(95, "Finalizando empaquetado limpio...")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if progress_cb:
        progress_cb(100, f"Completado en {elapsed_ms / 1000:.1f}s.")

    file_summary = file_res.summary_dict()
    readiness = evaluate_academic_readiness(
        before_metrics=before_m,
        after_metrics=after_m,
        neural=neural_report,
        file_info=file_summary,
    )

    report = {
        "elapsed_ms": elapsed_ms,
        "file": file_summary,
        "before_metrics": before_m,
        "after_metrics": after_m,
        "neural": neural_report,
        "readiness": readiness,
        "cleaned_text_preview": file_res.extracted_after_text[:4000] if file_res.extracted_after_text else "",
    }
    return file_res, report
