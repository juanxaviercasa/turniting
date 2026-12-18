"""Conector 100% local hacia el detector neuronal `ai-detect` (127.0.0.1:8765).

Comunica PurgaLocal Studio con la API REST local de `houtini-ai/ai-detect` exclusivamente
sobre direccion loopback para ejecutar inferencia neuronal (ONNX / PyTorch) en local
sobre texto directo y texto extraido de .docx / .pdf / .tex / .zip.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from humanizer_local.config import settings

ProgressCb = Callable[[int, str], None]

_VERDICT_ES = {
    "likely ai": "Probable IA",
    "likely human": "Probable Humano",
    "uncertain": "Incierto / Mixto",
    "mixed": "Mixto",
}

_CONFIDENCE_ES = {
    "high": "alta",
    "moderate": "moderada",
    "low": "baja",
}


@dataclass
class AiDetectStatus:
    available: bool
    base_url: str
    version: str | None = None
    default_model: str = "gpttrace-150m"
    ready_models: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "base_url": self.base_url,
            "version": self.version,
            "default_model": self.default_model,
            "ready_models": self.ready_models,
            "error": self.error,
        }


def check_aidetect_status(base_url: str | None = None) -> AiDetectStatus:
    """Consulta si el servidor local `ai-detect` responde en loopback y que modelos tiene listos."""
    try:
        validated = settings.validate_aidetect_url(base_url)
    except ValueError as exc:
        return AiDetectStatus(available=False, base_url=base_url or settings.aidetect_base_url, error=str(exc))

    try:
        fast_timeout = httpx.Timeout(connect=0.25, read=1.5, write=0.5, pool=0.5)
        with httpx.Client(timeout=fast_timeout) as client:
            resp = client.get(f"{validated}/api/state")
            resp.raise_for_status()
            data = resp.json()
            models = data.get("models", [])
            ready = [
                {
                    "id": m["id"],
                    "label": m.get("label", m["id"]),
                    "approx_mb": m.get("approx_mb"),
                    "runtime": m.get("runtime"),
                }
                for m in models
                if m.get("status") == "ready"
            ]
            default_m = data.get("default_model") or settings.aidetect_default_model
            if ready and all(m["id"] != default_m for m in ready):
                default_m = ready[0]["id"]
            return AiDetectStatus(
                available=True,
                base_url=validated,
                version=data.get("version"),
                default_model=default_m,
                ready_models=ready,
            )
    except Exception:
        return AiDetectStatus(
            available=False,
            base_url=validated,
            default_model=settings.aidetect_default_model,
            error="Detector neuronal local (127.0.0.1:8765) no esta activo.",
        )


def _summarize_scan(scan: dict[str, Any], base_url: str) -> dict[str, Any]:
    assessment = scan.get("assessment") or {}
    op = scan.get("operating_point") or {}
    sentences = scan.get("sentences") or []

    raw_label = str(assessment.get("label") or "Uncertain")
    verdict_es = _VERDICT_ES.get(raw_label.lower(), raw_label)
    conf_raw = str(assessment.get("confidence") or "low")
    conf_es = _CONFIDENCE_ES.get(conf_raw.lower(), conf_raw)

    flagged_count = op.get("flagged_sentences")
    if flagged_count is None:
        flagged_count = sum(1 for s in sentences if any((s.get("flags") or {}).values()))

    calibrated_pct = assessment.get("ai_pct")
    if calibrated_pct is None:
        calibrated_pct = op.get("calibrated_document_pct")

    sentence_details: list[dict[str, Any]] = []
    for s in sentences[:40]:
        flags_dict = s.get("flags") or {}
        is_flagged = any(flags_dict.values())
        diags = s.get("diagnostics") or []
        reasons = [
            f"{d.get('kind', '')}: '{d.get('match', '')}' -> {d.get('suggestion', '')}"
            for d in diags[:3]
            if isinstance(d, dict)
        ]
        sentence_details.append(
            {
                "sentence": s.get("sentence", ""),
                "label": s.get("label", ""),
                "ai_prob_pct": round(float(s.get("ai_prob") or 0.0) * 100.0, 1),
                "calibrated_pct": round(float(s.get("calibrated_prob") or 0.0) * 100.0, 1),
                "flagged": is_flagged,
                "reasons": reasons,
            }
        )

    raw_tells = scan.get("tells")
    tells_list: list[Any] = []
    if isinstance(raw_tells, dict):
        tells_list = list(raw_tells.get("structure") or []) + list(raw_tells.get("visual") or [])
    elif isinstance(raw_tells, list):
        tells_list = raw_tells

    tells = [
        {
            "severity": t.get("severity", "low"),
            "name": t.get("name", t.get("kind", "Estilo")),
            "detail": t.get("advice") or t.get("excerpt") or "",
        }
        for t in tells_list[:10]
        if isinstance(t, dict)
    ]

    return {
        "scan_id": scan.get("scan_id"),
        "model": scan.get("model"),
        "words": scan.get("words", 0),
        "verdict": verdict_es,
        "verdict_raw": raw_label,
        "calibrated_ai_pct": round(float(calibrated_pct), 1) if calibrated_pct is not None else None,
        "document_raw_ai_pct": round(float(scan.get("document_ai_pct") or 0.0), 1),
        "sentence_mean_ai_pct": round(float(scan.get("model_ai_pct") or 0.0), 1),
        "confidence": conf_es,
        "flagged_sentences": int(flagged_count),
        "total_sentences": len(sentences),
        "notes": assessment.get("notes") or [],
        "sentences": sentence_details,
        "tells": tells,
        "dashboard_url": scan.get("dashboard_url") or f"{base_url}/#/scan/{scan.get('scan_id', '')}",
    }


def _sample_for_neural(text: str, max_chars: int | None = None) -> tuple[str, str | None]:
    """Para tesis muy extensas, extrae muestra representativa (inicio, centro y cierre) para evitar timeouts en CPU."""
    limit = max_chars or settings.aidetect_max_chars
    clean = text.strip()
    if len(clean) <= limit:
        return clean, None

    p1 = int(limit * 0.40)
    p2 = int(limit * 0.30)
    p3 = limit - p1 - p2
    mid_start = max(p1, (len(clean) // 2) - (p2 // 2))
    sample = (
        clean[:p1].rstrip()
        + "\n\n"
        + clean[mid_start : mid_start + p2].strip()
        + "\n\n"
        + clean[-p3:].lstrip()
    )
    note = (
        f"Documento extenso ({len(clean):,} caracteres): el detector neuronal evaluó una muestra "
        f"representativa de {limit:,} caracteres (inicio, desarrollo y cierre) para responder rápido en CPU. "
        f"La limpieza forense de metadatos, Unicode y texto se aplicó al 100% del documento."
    )
    return sample, note


def _poll_job(
    client: httpx.Client,
    base_url: str,
    job_id: str,
    timeout_s: float,
    *,
    progress_cb: ProgressCb | None = None,
    pct_start: int = 72,
    pct_end: int = 97,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    t_begin = time.monotonic()
    stage_labels = {
        "queued": "En cola del detector neuronal...",
        "downloading": "Verificando pesos del modelo local...",
        "reading": "Preparando pasajes del documento...",
        "loading": "Cargando modelo neuronal ONNX en memoria...",
        "scoring": "Analizando oraciones y pasajes con red neuronal...",
        "tells": "Evaluando señales de estructura y estilo...",
        "perplexity": "Calculando perplejidad local...",
    }
    while time.monotonic() < deadline:
        resp = client.get(f"{base_url}/api/jobs/{job_id}")
        resp.raise_for_status()
        job = resp.json()
        state = job.get("state")
        if state == "done":
            if progress_cb:
                progress_cb(pct_end, "Análisis neuronal completado.")
            return job.get("result") or {}
        if state == "failed":
            raise RuntimeError(job.get("error") or "Error desconocido en el trabajo de ai-detect.")

        if progress_cb:
            prog = job.get("progress") or {}
            st = str(prog.get("stage") or "scoring")
            side = prog.get("side")
            elapsed = time.monotonic() - t_begin
            span = max(1, pct_end - pct_start)
            if side == "a":
                # Primera mitad (Antes)
                frac = 0.15 if st in {"queued", "reading", "loading"} else 0.40 if st == "scoring" else 0.48
                prefix = "Detector Neuronal (1/2 · Antes): "
            elif side == "b":
                # Segunda mitad (Despues)
                frac = 0.58 if st in {"queued", "reading", "loading"} else 0.85 if st == "scoring" else 0.95
                prefix = "Detector Neuronal (2/2 · Después): "
            else:
                frac = min(0.92, 0.15 + (elapsed / max(15.0, timeout_s * 0.25)) * 0.75)
                prefix = "Detector Neuronal: "
            pct = min(pct_end - 1, pct_start + int(span * frac))
            progress_cb(pct, prefix + stage_labels.get(st, f"Ejecutando etapa {st}..."))

        time.sleep(0.35)
    raise TimeoutError(f"ai-detect excedió el tiempo límite de {timeout_s:.0f}s.")


def scan_text_neural(
    text: str,
    *,
    model: str | None = None,
    progress_cb: ProgressCb | None = None,
) -> dict[str, Any]:
    """Ejecuta un escaneo neuronal local sobre un texto y devuelve resumen estructurado."""
    if not text or not text.strip():
        return {"available": False, "error": "Texto vacio para deteccion neuronal."}

    base_url = settings.validate_aidetect_url()
    selected_model = (model or settings.aidetect_default_model).strip()
    timeout_s = float(settings.aidetect_timeout_seconds)
    sampled_text, sampling_note = _sample_for_neural(text)

    with httpx.Client(timeout=timeout_s) as client:
        start_resp = client.post(
            f"{base_url}/api/start/scan",
            json={"text": sampled_text, "models": [selected_model]},
        )
        start_resp.raise_for_status()
        job_id = start_resp.json()["job_id"]
        result = _poll_job(client, base_url, job_id, timeout_s, progress_cb=progress_cb)
        scan_id = result["scan_id"]
        scan_resp = client.get(f"{base_url}/api/scans/{scan_id}")
        scan_resp.raise_for_status()
        summary = _summarize_scan(scan_resp.json(), base_url)
        return {"available": True, "sampling_note": sampling_note, **summary}


def _split_into_chunks(text: str, chunk_chars: int = 24000) -> list[str]:
    """Divide una tesis extensa en bloques completos por saltos de parrafo sin perder texto."""
    paragraphs = text.split("\n")
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for p in paragraphs:
        if cur and (cur_len + len(p) + 1) > chunk_chars:
            chunks.append("\n".join(cur))
            cur = [p]
            cur_len = len(p)
        else:
            cur.append(p)
            cur_len += len(p) + 1
    if cur:
        chunks.append("\n".join(cur))
    return [c for c in chunks if c.strip()]


def compare_texts_neural(
    before_text: str,
    after_text: str,
    *,
    model: str | None = None,
    full_document: bool = False,
    progress_cb: ProgressCb | None = None,
) -> dict[str, Any]:
    """Compara Antes vs. Despues contra `ai-detect` local (modo rapido o 100% completo por bloques)."""
    if not before_text.strip() or not after_text.strip():
        return {"available": False, "error": "Se requiere texto antes y despues para la comparacion neuronal."}

    base_url = settings.validate_aidetect_url()
    selected_model = (model or settings.aidetect_default_model).strip()
    timeout_s = float(settings.aidetect_timeout_seconds)

    if full_document and len(before_text.strip()) > settings.aidetect_max_chars:
        before_chunks = _split_into_chunks(before_text, chunk_chars=24000)
        after_chunks = _split_into_chunks(after_text, chunk_chars=24000)
        n_blocks = max(len(before_chunks), len(after_chunks))
        # Alinear pares de bloques
        pairs = [
            (
                before_chunks[min(i, len(before_chunks) - 1)],
                after_chunks[min(i, len(after_chunks) - 1)],
            )
            for i in range(n_blocks)
        ]

        b_cal_list: list[float] = []
        a_cal_list: list[float] = []
        b_raw_list: list[float] = []
        a_raw_list: list[float] = []
        b_mean_list: list[float] = []
        a_mean_list: list[float] = []
        b_flagged = 0
        a_flagged = 0
        b_total_s = 0
        a_total_s = 0
        b_words = 0
        a_words = 0
        sample_sentences: list[dict[str, Any]] = []

        with httpx.Client(timeout=timeout_s) as client:
            for idx, (b_blk, a_blk) in enumerate(pairs, start=1):
                seg_start = 72 + int(((idx - 1) / n_blocks) * 25)
                seg_end = 72 + int((idx / n_blocks) * 25)
                if progress_cb:
                    progress_cb(seg_start, f"Detector Neuronal completo: analizando bloque {idx}/{n_blocks}...")
                start_resp = client.post(
                    f"{base_url}/api/start/compare",
                    json={"a": {"text": b_blk}, "b": {"text": a_blk}, "models": [selected_model]},
                )
                start_resp.raise_for_status()
                job_id = start_resp.json()["job_id"]
                result = _poll_job(
                    client,
                    base_url,
                    job_id,
                    timeout_s,
                    progress_cb=progress_cb,
                    pct_start=seg_start,
                    pct_end=seg_end,
                )
                sa = _summarize_scan(client.get(f"{base_url}/api/scans/{result['a']}").json(), base_url)
                sb = _summarize_scan(client.get(f"{base_url}/api/scans/{result['b']}").json(), base_url)
                if sa["calibrated_ai_pct"] is not None:
                    b_cal_list.append(sa["calibrated_ai_pct"])
                if sb["calibrated_ai_pct"] is not None:
                    a_cal_list.append(sb["calibrated_ai_pct"])
                b_raw_list.append(sa["document_raw_ai_pct"])
                a_raw_list.append(sb["document_raw_ai_pct"])
                b_mean_list.append(sa["sentence_mean_ai_pct"])
                a_mean_list.append(sb["sentence_mean_ai_pct"])
                b_flagged += sa["flagged_sentences"]
                a_flagged += sb["flagged_sentences"]
                b_total_s += sa["total_sentences"]
                a_total_s += sb["total_sentences"]
                b_words += sa["words"]
                a_words += sb["words"]
                if len(sample_sentences) < 40:
                    sample_sentences.extend(sb["sentences"][: max(0, 40 - len(sample_sentences))])

        def _avg(vals: list[float]) -> float:
            return round(sum(vals) / len(vals), 1) if vals else 0.0

        b_cal = _avg(b_cal_list) if b_cal_list else _avg(b_raw_list)
        a_cal = _avg(a_cal_list) if a_cal_list else _avg(a_raw_list)
        b_verdict = "Probable IA" if b_cal >= 55 else "Incierto / Mixto" if b_cal >= 35 else "Probable Humano"
        a_verdict = "Probable IA" if a_cal >= 55 else "Incierto / Mixto" if a_cal >= 35 else "Probable Humano"

        return {
            "available": True,
            "model": selected_model,
            "sampling_note": f"Análisis neuronal completo del 100% del documento ejecutado en {n_blocks} bloques secuenciales sin truncamiento ({b_words:,} palabras).",
            "before": {
                "model": selected_model,
                "words": b_words,
                "verdict": b_verdict,
                "calibrated_ai_pct": b_cal,
                "document_raw_ai_pct": _avg(b_raw_list),
                "sentence_mean_ai_pct": _avg(b_mean_list),
                "confidence": "alta",
                "flagged_sentences": b_flagged,
                "total_sentences": b_total_s,
                "sentences": [],
            },
            "after": {
                "model": selected_model,
                "words": a_words,
                "verdict": a_verdict,
                "calibrated_ai_pct": a_cal,
                "document_raw_ai_pct": _avg(a_raw_list),
                "sentence_mean_ai_pct": _avg(a_mean_list),
                "confidence": "alta",
                "flagged_sentences": a_flagged,
                "total_sentences": a_total_s,
                "sentences": sample_sentences,
            },
            "delta": {
                "calibrated_ai_pct": round(a_cal - b_cal, 1),
                "document_raw_ai_pct": round(_avg(a_raw_list) - _avg(b_raw_list), 1),
                "sentence_mean_ai_pct": round(_avg(a_mean_list) - _avg(b_mean_list), 1),
                "flagged_sentences": a_flagged - b_flagged,
            },
        }

    sample_before, note_before = _sample_for_neural(before_text)
    sample_after, _ = _sample_for_neural(after_text)

    with httpx.Client(timeout=timeout_s) as client:
        start_resp = client.post(
            f"{base_url}/api/start/compare",
            json={
                "a": {"text": sample_before},
                "b": {"text": sample_after},
                "models": [selected_model],
            },
        )
        start_resp.raise_for_status()
        job_id = start_resp.json()["job_id"]
        result = _poll_job(client, base_url, job_id, timeout_s, progress_cb=progress_cb)

        scan_a = client.get(f"{base_url}/api/scans/{result['a']}").json()
        scan_b = client.get(f"{base_url}/api/scans/{result['b']}").json()

    before_sum = _summarize_scan(scan_a, base_url)
    after_sum = _summarize_scan(scan_b, base_url)

    cal_delta = None
    if before_sum["calibrated_ai_pct"] is not None and after_sum["calibrated_ai_pct"] is not None:
        cal_delta = round(after_sum["calibrated_ai_pct"] - before_sum["calibrated_ai_pct"], 1)

    return {
        "available": True,
        "model": selected_model,
        "sampling_note": note_before,
        "before": before_sum,
        "after": after_sum,
        "delta": {
            "calibrated_ai_pct": cal_delta,
            "document_raw_ai_pct": round(after_sum["document_raw_ai_pct"] - before_sum["document_raw_ai_pct"], 1),
            "sentence_mean_ai_pct": round(after_sum["sentence_mean_ai_pct"] - before_sum["sentence_mean_ai_pct"], 1),
            "flagged_sentences": after_sum["flagged_sentences"] - before_sum["flagged_sentences"],
        },
    }
