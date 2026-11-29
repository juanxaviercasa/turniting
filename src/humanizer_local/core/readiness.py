"""Evaluador de preparacion academica y guia de proximos pasos (referencia Turnitin).

Combina las 3 capas locales de PurgaLocal Studio (integridad forense Unicode/texto oculto/metadatos,
naturalidad estilometrica y puntaje del detector neuronal local) para ofrecer un diagnostico claro
y honesto en espanol: en que banda de referencia esta el trabajo, si conviene hacer otra pasada
automatica y cuales son los pasos exactos antes de subirlo a Turnitin.
"""

from __future__ import annotations

from typing import Any


def _extract_neural_pct(scan: dict[str, Any] | None) -> float | None:
    if not scan or not isinstance(scan, dict):
        return None
    for key in ("calibrated_ai_pct", "document_raw_ai_pct", "ai_prob_pct"):
        val = scan.get(key)
        if val is not None:
            try:
                return round(float(val), 1)
            except (TypeError, ValueError):
                pass
    return None


def _is_likely_header_or_cover(sentence: str) -> bool:
    txt = (sentence or "").strip()
    if not txt:
        return True
    letters = [ch for ch in txt if ch.isalpha()]
    if not letters:
        return True
    upper_ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
    return upper_ratio >= 0.72


def evaluate_academic_readiness(
    *,
    before_metrics: dict[str, Any] | None = None,
    after_metrics: dict[str, Any] | None = None,
    neural: dict[str, Any] | None = None,
    file_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calcula el semaforo de preparacion academica y los proximos pasos concretos."""
    after_m = after_metrics or before_metrics or {}
    lang = str(after_m.get("language") or (before_metrics or {}).get("language") or "es").lower()
    risk_after = float(after_m.get("uniformity_risk_score") or 0.0)
    slop_after = int(after_m.get("ai_slop_hits") or 0)
    uni_after = int(after_m.get("unicode_artifacts_count") or 0)
    burst_cv = float(after_m.get("burstiness_cv") or 0.0)

    meta_removed = int((file_info or {}).get("metadata_removed_count") or 0)
    uni_purged = int((file_info or {}).get("unicode_removed_count") or 0)

    neural_avail = bool(neural and neural.get("available"))
    na = (neural or {}).get("after") or (neural or {}).get("before") or {}
    nb = (neural or {}).get("before") or {}
    neural_after_pct = _extract_neural_pct(na) if neural_avail else None
    neural_before_pct = _extract_neural_pct(nb) if neural_avail else None

    # Distinguir oraciones marcadas que son cuerpo narrativo vs. caratulas en MAYUSCULAS
    sentences = list(na.get("sentences") or []) if neural_avail else []
    red_sentences_all = [
        s for s in sentences if s.get("flagged") or float(s.get("ai_prob_pct") or 0.0) >= 75.0
    ]
    red_narrative = [s for s in red_sentences_all if not _is_likely_header_or_cover(str(s.get("sentence") or ""))]
    red_headers = len(red_sentences_all) - len(red_narrative)

    # 1. Integridad forense (banderas Turnitin: Hidden Text / Replaced Characters)
    forensic_ok = uni_after == 0
    # 2. Naturalidad estilometrica determinista
    stylo_ok = risk_after < 20.0 and slop_after == 0

    # 3. Clasificacion respecto a los umbrales de referencia de Turnitin AI Writing Indicator:
    #    - 0% - 19%: Turnitin lo marca como 0% o *% (bajo umbral fiable de 20%) -> Zona segura
    #    - 20% - 39%: Zona de revision focalizada
    #    - >= 40%: Zona de riesgo alto (requiere reescritura sintactica)
    if neural_after_pct is not None:
        primary_pct = neural_after_pct
        if primary_pct < 20.0 and forensic_ok and stylo_ok:
            level = "ready"
            status_label = "LISTO PARA REVISIÓN FINAL"
            turnitin_band = "0% – 19% (Zona segura · debajo del umbral de reporte fiable de Turnitin)"
        elif primary_pct < 40.0 and forensic_ok:
            level = "review"
            status_label = "LIMPIEZA FORENSE COMPLETA · REVISIÓN FOCALIZADA"
            turnitin_band = "20% – 39% (Zona de precaución · revisar solo párrafos marcados en rojo)"
        else:
            level = "rewrite"
            status_label = "REQUIERE REESCRITURA SINTÁCTICA ANTES DE ENTREGAR"
            turnitin_band = "40% – 100% (Zona de riesgo alto en indicador de escritura IA)"
    else:
        primary_pct = round(risk_after, 1)
        if forensic_ok and risk_after < 20.0 and slop_after == 0:
            level = "ready"
            status_label = "LIMPIEZA FORENSE Y ESTILOMÉTRICA ÓPTIMA"
            turnitin_band = "Sin evaluación neuronal activa (solo verificación forense/estilométrica)"
        elif forensic_ok and risk_after < 40.0:
            level = "review"
            status_label = "ACEPTABLE · RECOMENDABLE VERIFICAR CON DETECTOR NEURONAL"
            turnitin_band = "Sin evaluación neuronal activa (riesgo estilométrico moderado)"
        else:
            level = "rewrite"
            status_label = "REQUIERE LIMPIEZA ADICIONAL O REESCRITURA"
            turnitin_band = "Sin evaluación neuronal activa (riesgo estilométrico alto)"

    # Decidir honestamente si sirve volver a pasar el limpiador determinista
    needs_another_pass = (not forensic_ok) or (slop_after > 0) or (risk_after >= 30.0)
    if needs_another_pass:
        another_pass_verdict = (
            "SÍ conviene hacer otra pasada determinista subiendo la Intensidad a 80%–90% "
            f"(aún quedan {slop_after} clichés IA y riesgo estilométrico de {risk_after:.1f})."
        )
    else:
        another_pass_verdict = (
            "NO necesitas repetir la pasada automática: el purgador determinista ya alcanzó su techo óptimo "
            f"(0 clichés IA, 0 huellas Unicode residuales y riesgo estilométrico de {risk_after:.1f}/100). "
            "Volver a pasarlo en modo 0% IA casi no cambiará el puntaje neuronal."
        )

    # Construir checklist accionable de proximos pasos
    next_steps: list[str] = []

    if needs_another_pass:
        next_steps.append(
            "Ejecuta una nueva pasada en PurgaLocal Studio subiendo la Intensidad a 80%–90% (sin perder tus términos protegidos)."
        )
    else:
        next_steps.append(
            "Limpieza técnica lista: tu documento quedó libre de marcas Unicode invisibles, texto blanco oculto, historial w:rsid* y clichés automáticos de IA (evita banderas de integridad de Turnitin)."
        )

    if neural_after_pct is not None and neural_after_pct >= 20.0:
        if red_narrative:
            next_steps.append(
                f"Revisa únicamente los {len(red_narrative)} fragmentos narrativos marcados en rojo (>=75% IA) en la tabla inferior y reescríbelos con tu propia redacción académica (cambiando el orden sintáctico, no solo sinónimos), o pide a tu IA por MCP / Ollama local que los parafrasee conservando tus citas."
            )
        elif red_headers > 0:
            next_steps.append(
                f"Las {red_headers} marcas rojas detectadas corresponden a títulos o carátula en MAYÚSCULAS (falso positivo habitual del modelo inglés gpttrace-150m sobre español formal). Revisa brevemente los párrafos en ámbar del cuerpo de la tesis si deseas mayor margen."
            )
        else:
            next_steps.append(
                "Para bajar el indicador neuronal por debajo del 20% de referencia, aplica una pasada de reescritura sintáctica natural (manual, Ollama local o vía MCP) en los párrafos más extensos del marco teórico y conclusiones."
            )
    elif neural_after_pct is not None:
        next_steps.append(
            f"Tu indicador neuronal local ({neural_after_pct:.1f}%) ya está por debajo del umbral de referencia del 20% de Turnitin; haz solo una lectura humana rápida para validar coherencia y estilo."
        )
    else:
        next_steps.append(
            "Activa la casilla 'Evaluar con Detector Neuronal' para obtener además una referencia porcentual por oración antes de la entrega."
        )

    if lang == "es" and neural_avail:
        next_steps.append(
            "Nota de idioma: el modelo neuronal local (gpttrace-150m) está calibrado principalmente para inglés; en tesis en español úsalo como guía relativa por párrafo, no como el puntaje exacto final de Turnitin."
        )

    next_steps.append(
        "Verificación de Similitud / Plagio (muy importante): Turnitin genera DOS puntajes independientes — (1) Escritura IA y (2) Similitud contra fuentes de internet/repositorios. Antes de entregar, confirma que toda cita literal tenga comillas y referencia APA/IEEE correcta y que las fuentes citadas estén bien parafraseadas."
    )

    return {
        "level": level,  # ready | review | rewrite
        "status_label": status_label,
        "turnitin_band": turnitin_band,
        "primary_ai_pct": neural_after_pct,
        "before_ai_pct": neural_before_pct,
        "stylometry_risk_after": round(risk_after, 1),
        "slop_after": slop_after,
        "unicode_remaining": uni_after,
        "unicode_purged": uni_purged,
        "metadata_purged": meta_removed,
        "burstiness_cv": round(burst_cv, 3),
        "flagged_narrative_count": len(red_narrative),
        "flagged_header_count": red_headers,
        "needs_another_deterministic_pass": needs_another_pass,
        "another_pass_verdict": another_pass_verdict,
        "next_steps": next_steps,
        "reference_scale": [
            {"range": "0% – 19%", "label": "Zona segura (Turnitin muestra 0% o *%)", "tone": "good"},
            {"range": "20% – 39%", "label": "Revisión focalizada (parafrasear solo párrafos rojos)", "tone": "warn"},
            {"range": "40% – 100%", "label": "Riesgo alto (reescritura sintáctica recomendada)", "tone": "bad"},
        ],
        "disclaimer": (
            "Referencia orientativa local basada en los umbrales públicos de Turnitin AI Writing Indicator y banderas de integridad. "
            "No sustituye al motor propietario de Turnitin ni evalúa similitud/plagio contra bases de datos externas."
        ),
    }
