"""Generador 100% local de informes forenses y neuronales descargables (HTML imprimible y JSON)."""

from __future__ import annotations

from datetime import datetime
import html
import json
from typing import Any

from humanizer_local.core.readiness import evaluate_academic_readiness


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _scan_ai_pct(scan: dict[str, Any] | None) -> float | None:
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


def _scan_verdict(scan: dict[str, Any] | None) -> str:
    if not scan or not isinstance(scan, dict):
        return ""
    return str(scan.get("verdict") or scan.get("verdict_es") or "")


def build_report_json_bytes(report: dict[str, Any]) -> bytes:
    """Serializa el reporte completo (sin buffers binarios) en JSON legible UTF-8."""
    sanitized = {k: v for k, v in report.items() if k != "download"}
    if not sanitized.get("readiness"):
        sanitized["readiness"] = evaluate_academic_readiness(
            before_metrics=sanitized.get("before_metrics"),
            after_metrics=sanitized.get("after_metrics"),
            neural=sanitized.get("neural"),
            file_info=sanitized.get("file"),
        )
    sanitized["generated_at"] = datetime.now().isoformat(timespec="seconds")
    return json.dumps(sanitized, ensure_ascii=False, indent=2).encode("utf-8")


def build_report_html_bytes(report: dict[str, Any], title: str = "Informe Forense PurgaLocal Studio") -> bytes:
    """Construye un informe HTML 100% autonomo (0 CDNs) listo para abrir o imprimir a PDF."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    file_info = report.get("file") or {}
    filename = file_info.get("filename") or title
    elapsed_ms = float(report.get("elapsed_ms") or 0.0)
    elapsed_txt = f"{elapsed_ms / 1000:.2f} s" if elapsed_ms >= 1000 else f"{elapsed_ms:.0f} ms"

    before_m = report.get("before_metrics") or {}
    after_m = report.get("after_metrics") or {}
    neural = report.get("neural") or {}
    readiness = report.get("readiness") or evaluate_academic_readiness(
        before_metrics=before_m or None,
        after_metrics=after_m or None,
        neural=neural or None,
        file_info=file_info or None,
    )

    meta_removed = list(file_info.get("metadata_removed") or [])
    meta_count = int(file_info.get("metadata_removed_count") or len(meta_removed))
    uni_count = int(
        file_info.get("unicode_removed_count")
        or (report.get("stages") or {}).get("unicode", {}).get("total_removed_or_normalized")
        or 0
    )
    c2pa_txt = "DETECTADO Y PURGADO" if file_info.get("c2pa_detected") else "No detectado"

    # Resumen neuronal real (lee calibrated_ai_pct / document_raw_ai_pct / verdict)
    neural_kpi_val = "No ejecutado"
    neural_kpi_sub = "Solo auditoría forense y estilométrica"
    neural_section_html = ""

    if neural and neural.get("available"):
        nb = neural.get("before") or {}
        na = neural.get("after") or {}
        target = na or nb
        model_name = neural.get("model") or target.get("model") or "local"
        b_pct = _scan_ai_pct(nb)
        a_pct = _scan_ai_pct(na)
        t_pct = _scan_ai_pct(target)
        verdict_txt = _scan_verdict(na) or _scan_verdict(target)

        if b_pct is not None and a_pct is not None:
            delta = round(a_pct - b_pct, 1)
            sign = "+" if delta > 0 else ""
            neural_kpi_val = f"{b_pct:.1f}% → {a_pct:.1f}%"
            neural_kpi_sub = f"{model_name} ({sign}{delta} pts · {verdict_txt})"
        elif t_pct is not None:
            neural_kpi_val = f"{t_pct:.1f}%"
            neural_kpi_sub = f"{model_name} ({verdict_txt})"

        sample_note_raw = neural.get("sampling_note") or target.get("sampling_note") or ""
        sample_note = f"<p class='note'>{_esc(sample_note_raw)}</p>" if sample_note_raw else ""

        mean_line = ""
        if nb.get("sentence_mean_ai_pct") is not None and na.get("sentence_mean_ai_pct") is not None:
            mean_line = (
                f"<p class='note'><strong>Puntaje calibrado global:</strong> {_esc(neural_kpi_val)} · "
                f"<strong>Media por oración:</strong> {_esc(nb.get('sentence_mean_ai_pct'))}% → {_esc(na.get('sentence_mean_ai_pct'))}% · "
                f"<strong>Oraciones marcadas:</strong> {_esc(na.get('flagged_sentences', 0))}/{_esc(na.get('total_sentences', 0))}</p>"
            )

        sent_rows = []
        for idx, s in enumerate(target.get("sentences") or [], start=1):
            prob = float(s.get("ai_prob_pct") or 0.0)
            badge_cls = "bad" if s.get("flagged") or prob >= 75 else ("warn" if prob >= 55 else "good")
            reasons = " · ".join(str(r) for r in (s.get("reasons") or []))
            reasons_html = f"<div class='subtext'>{_esc(reasons)}</div>" if reasons else ""
            sent_rows.append(
                f"<tr>"
                f"<td class='num'>{idx}</td>"
                f"<td>{_esc(s.get('sentence', ''))}{reasons_html}</td>"
                f"<td class='num'><span class='badge {badge_cls}'>{prob:.1f}% IA</span></td>"
                f"</tr>"
            )
        rows_html = "".join(sent_rows) or "<tr><td colspan='3'>Sin oraciones evaluables.</td></tr>"
        neural_section_html = f"""
        <section class="card">
          <h2>Diagnóstico Neuronal por Oración ({_esc(model_name)})</h2>
          {mean_line}
          {sample_note}
          <table>
            <thead>
              <tr><th style="width:46px;">#</th><th>Fragmento evaluado</th><th style="width:115px;">Prob. IA</th></tr>
            </thead>
            <tbody>{rows_html}</tbody>
          </table>
        </section>
        """
    elif neural and neural.get("error"):
        neural_kpi_val = "No disponible"
        neural_kpi_sub = str(neural.get("error"))

    # Tarjeta de Preparacion Academica (Referencia Turnitin)
    lvl = readiness.get("level", "review")
    lvl_cls = "good" if lvl == "ready" else ("warn" if lvl == "review" else "bad")
    marker_pct = readiness.get("primary_ai_pct")
    if marker_pct is None:
        marker_pct = readiness.get("stylometry_risk_after", 0.0)
    marker_clamped = max(0.0, min(100.0, float(marker_pct or 0.0)))
    steps_li = "".join(f"<li>{_esc(step)}</li>" for step in (readiness.get("next_steps") or []))

    readiness_html = f"""
    <section class="card readiness-card readiness-{lvl_cls}">
      <div class="readiness-head">
        <div>
          <h2 style="margin:0;">Diagnóstico de Preparación Académica (Referencia Turnitin)</h2>
          <div class="meta" style="margin-top:4px;">{_esc(readiness.get('turnitin_band', ''))}</div>
        </div>
        <span class="badge {lvl_cls}" style="font-size:13px; padding:5px 12px;">{_esc(readiness.get('status_label', ''))}</span>
      </div>

      <div class="scale-wrap">
        <div class="scale-bar">
          <div class="scale-seg seg-good" style="width:20%;">0–19%<br/><span>Zona segura</span></div>
          <div class="scale-seg seg-warn" style="width:20%;">20–39%<br/><span>Revisión</span></div>
          <div class="scale-seg seg-bad" style="width:60%;">40–100%<br/><span>Riesgo alto IA</span></div>
          <div class="scale-marker" style="--marker-left:{marker_clamped:.1f}%;" title="Posición actual: {marker_clamped:.1f}%">
            <span>Tu trabajo: {marker_clamped:.1f}%</span>
          </div>
        </div>
      </div>

      <div class="pass-box">
        <strong>¿Conviene hacer otra pasada de limpieza automática?</strong><br/>
        {_esc(readiness.get('another_pass_verdict', ''))}
      </div>

      <h3 style="margin:12px 0 6px 0; font-size:14px;">Próximos pasos recomendados antes de subir a Turnitin</h3>
      <ol class="steps-list">{steps_li}</ol>
      <p class="subtext" style="margin-top:10px;"><em>{_esc(readiness.get('disclaimer', ''))}</em></p>
    </section>
    """

    # Tabla estilométrica Antes -> Después (usa unicode_artifacts_count real)
    stylo_section_html = ""
    if before_m:
        metrics_def = [
            ("Índice de uniformidad (riesgo 0-100)", "uniformity_risk_score", ""),
            ("Palabras totales", "word_count", ""),
            ("Clichés de IA (Wikipedia Signs)", "ai_slop_hits", ""),
            ("Huellas Unicode invisibles/anómalas", "unicode_artifacts_count", ""),
            ("Burstiness (CV longitud oraciones)", "burstiness_cv", ""),
            ("Diversidad léxica móvil (MATTR)", "mattr", ""),
            ("Entropía compresión ZipPy (LZMA)", "zippy_lzma_ratio", ""),
        ]
        s_rows = []
        for label, key, suffix in metrics_def:
            bv = before_m.get(key, "—")
            av = after_m.get(key, "—") if after_m else "—"
            s_rows.append(
                f"<tr><td>{_esc(label)}</td><td class='num'>{_esc(bv)}{suffix}</td><td class='num'><strong>{_esc(av)}{suffix}</strong></td></tr>"
            )
        stylo_section_html = f"""
        <section class="card">
          <h2>Auditoría Estilométrica (Antes → Después)</h2>
          <table>
            <thead>
              <tr><th>Indicador</th><th style="width:140px;">Antes</th><th style="width:140px;">Después</th></tr>
            </thead>
            <tbody>{"".join(s_rows)}</tbody>
          </table>
        </section>
        """

    # Metadatos forenses purgados
    meta_rows = "".join(
        f"<tr><td>{_esc(item)}</td><td class='num'><span class='badge good'>Purgado</span></td></tr>"
        for item in meta_removed
    ) or "<tr><td>No se detectaron metadatos residuales ni manifiestos C2PA.</td><td class='num'><span class='badge good'>Limpio</span></td></tr>"

    # Hallazgos Unicode (en modo texto o si vienen incluidos)
    uni_findings = ((report.get("stages") or {}).get("unicode") or {}).get("findings") or []
    uni_section_html = ""
    if uni_findings:
        u_rows = "".join(
            f"<tr><td><code>{_esc(f.get('codepoint'))}</code></td><td>{_esc(f.get('name'))}</td><td>{_esc(f.get('category'))}</td><td class='num'><strong>×{_esc(f.get('count'))}</strong></td></tr>"
            for f in uni_findings
        )
        uni_section_html = f"""
        <section class="card">
          <h2>Mapa Forense Unicode</h2>
          <table>
            <thead>
              <tr><th>Código</th><th>Nombre</th><th>Categoría</th><th style="width:90px;">Cantidad</th></tr>
            </thead>
            <tbody>{u_rows}</tbody>
          </table>
        </section>
        """

    risk_kpi = "—"
    if before_m and after_m:
        risk_kpi = f"{before_m.get('uniformity_risk_score', '—')} → {after_m.get('uniformity_risk_score', '—')}"
    elif before_m:
        risk_kpi = str(before_m.get("uniformity_risk_score", "—"))

    html_doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Informe Forense — {_esc(filename)}</title>
  <style>
    :root {{
      --bg: #f8fafc; --card: #ffffff; --text: #0f172a; --muted: #475569;
      --border: #cbd5e1; --accent: #0284c7; --good: #15803d; --warn: #b45309; --bad: #b91c1c;
    }}
    * {{ box-sizing: border-box; }}
    body {{ font-family: "Segoe UI", system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 24px; line-height: 1.5; }}
    .wrap {{ max-width: 1020px; margin: 0 auto; }}
    header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 20px; border-bottom: 2px solid var(--accent); padding-bottom: 14px; }}
    h1 {{ margin: 0 0 4px 0; font-size: 22px; }}
    h2 {{ margin: 0 0 12px 0; font-size: 16px; color: var(--accent); }}
    .meta {{ font-size: 13px; color: var(--muted); }}
    .print-btn {{ background: var(--accent); color: #fff; border: none; border-radius: 8px; padding: 9px 15px; font-weight: 600; cursor: pointer; font-size: 13px; }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 18px; }}
    .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }}
    .kpi-val {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
    .kpi-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 16px; }}
    .readiness-good {{ border-left: 5px solid var(--good); }}
    .readiness-warn {{ border-left: 5px solid var(--warn); }}
    .readiness-bad {{ border-left: 5px solid var(--bad); }}
    .readiness-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }}
    .scale-wrap {{ margin: 28px 0 14px 0; }}
    .scale-bar {{ position: relative; display: flex; border-radius: 8px; overflow: visible; border: 1px solid var(--border); font-size: 11.5px; font-weight: 700; text-align: center; }}
    .scale-seg {{ padding: 7px 4px; line-height: 1.25; }}
    .scale-seg span {{ font-weight: 400; font-size: 10.5px; }}
    .seg-good {{ background: #dcfce7; color: #166534; border-radius: 7px 0 0 7px; }}
    .seg-warn {{ background: #fef3c7; color: #92400e; }}
    .seg-bad {{ background: #fee2e2; color: #991b1b; border-radius: 0 7px 7px 0; }}
    .scale-marker {{ position: absolute; top: -24px; left: clamp(54px, var(--marker-left, 50%), calc(100% - 54px)); transform: translateX(-50%); background: #0f172a; color: #fff; padding: 2px 8px; border-radius: 999px; font-size: 11px; white-space: nowrap; }}
    .scale-marker::after {{ content: ""; position: absolute; left: 50%; bottom: -5px; transform: translateX(-50%); border-width: 5px 5px 0 5px; border-style: solid; border-color: #0f172a transparent transparent transparent; }}
    .pass-box {{ background: #f1f5f9; border-radius: 8px; padding: 10px 12px; font-size: 13px; margin-top: 8px; }}
    .steps-list {{ margin: 0; padding-left: 20px; font-size: 13px; display: grid; gap: 6px; }}
    .card {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    @media (max-width: 640px) {{
      body {{ padding: 12px; }}
      header {{ flex-direction: column; }}
      h1 {{ font-size: 18px; }}
      .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }}
      .kpi-val {{ font-size: 16px; }}
      .print-btn {{ width: 100%; }}
    }}
    th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    td.num, th.num {{ text-align: right; white-space: nowrap; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 12px; }}
    .badge.good {{ background: #dcfce7; color: var(--good); }}
    .badge.warn {{ background: #fef3c7; color: var(--warn); }}
    .badge.bad {{ background: #fee2e2; color: var(--bad); }}
    .subtext {{ font-size: 11.5px; color: var(--muted); margin-top: 4px; }}
    .note {{ font-size: 12.5px; color: var(--muted); margin: 0 0 10px 0; }}
    footer {{ font-size: 12px; color: var(--muted); text-align: center; margin-top: 20px; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .print-btn {{ display: none; }}
      .card {{ break-inside: avoid; border-color: #94a3b8; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Informe Forense y Estilométrico — PurgaLocal Studio</h1>
        <div class="meta"><strong>Documento:</strong> {_esc(filename)} · <strong>Fecha:</strong> {_esc(now_str)} · <strong>Duración:</strong> {_esc(elapsed_txt)}</div>
      </div>
      <button class="print-btn" onclick="window.print()">Imprimir / Guardar como PDF</button>
    </header>

    <div class="kpis">
      <div class="kpi"><div class="kpi-label">Riesgo Estilométrico</div><div class="kpi-val">{_esc(risk_kpi)}</div><div class="kpi-sub">Menor = más natural (ideal &lt; 20)</div></div>
      <div class="kpi"><div class="kpi-label">Detector Neuronal</div><div class="kpi-val">{_esc(neural_kpi_val)}</div><div class="kpi-sub">{_esc(neural_kpi_sub)}</div></div>
      <div class="kpi"><div class="kpi-label">Unicode Purgados</div><div class="kpi-val">{uni_count}</div><div class="kpi-sub">Ancho cero / Tags / Homóglifos</div></div>
      <div class="kpi"><div class="kpi-label">Metadatos / C2PA</div><div class="kpi-val">{meta_count}</div><div class="kpi-sub">C2PA: {_esc(c2pa_txt)}</div></div>
    </div>

    {readiness_html}
    {stylo_section_html}
    {neural_section_html}
    {uni_section_html}

    <section class="card">
      <h2>Registro Forense de Metadatos y Trazas Purgadas</h2>
      <table>
        <thead>
          <tr><th>Elemento detectado</th><th style="width:110px; text-align:right;">Estado</th></tr>
        </thead>
        <tbody>{meta_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Glosario rápido: qué significa cada número de este informe</h2>
      <table>
        <thead>
          <tr><th style="width:210px;">Métrica / Concepto</th><th style="width:125px;">Valor ideal</th><th>Interpretación práctica</th></tr>
        </thead>
        <tbody>
          <tr><td><strong>Riesgo Estilométrico (0–100)</strong></td><td><span class="badge good">&lt; 20</span></td><td>Uniformidad mecánica y clichés detectados. Menor = redacción más natural.</td></tr>
          <tr><td><strong>Detector Neuronal (%)</strong></td><td><span class="badge good">0% – 19%</span></td><td>Referencia Turnitin AI Writing: <code>0–19%</code> zona segura (<code>*%</code>), <code>20–39%</code> revisión focalizada, <code>&ge;40%</code> riesgo alto.</td></tr>
          <tr><td><strong>Clichés IA / Unicode</strong></td><td><span class="badge good">0 / 0</span></td><td>Frases de molde LLM y caracteres invisibles/homóglifos (evita alertas <em>Hidden Text / Replaced Characters</em> de Turnitin).</td></tr>
          <tr><td><strong>Burstiness (CV)</strong></td><td><span class="badge good">&ge; 0.45</span></td><td>Variación de longitud entre oraciones cortas y largas; valores bajos (&lt;0.30) reflejan cadencia uniforme.</td></tr>
          <tr><td><strong>Diversidad (MATTR)</strong></td><td><span class="badge good">&ge; 0.70</span></td><td>Riqueza de vocabulario móvil (ventanas de 50 palabras, de 0.00 a 1.00).</td></tr>
          <tr><td><strong>Entropía ZipPy (LZMA)</strong></td><td><span class="badge good">Más alto</span></td><td>Compresión incremental frente a texto LLM; mayor valor = menor previsibilidad mecánica.</td></tr>
          <tr><td><strong>Intensidad (0–100%)</strong></td><td><strong>65% rec.</strong></td><td><code>0%</code> solo metadatos/Unicode; <code>65%</code> equilibrio académico; <code>85–100%</code> máxima variación determinística.</td></tr>
        </tbody>
      </table>
      <p class="subtext" style="margin-top:8px;"><strong>Nota de idioma:</strong> el modelo neuronal local <code>gpttrace-150m</code> está calibrado para inglés, por lo que en tesis en español suele puntuar alto carátulas en MAYÚSCULAS. Prioriza siempre los párrafos narrativos del cuerpo del documento.</p>
    </section>

    <footer>Generado 100% en local por PurgaLocal Studio · Cero servidores externos · Cero retención en disco.</footer>
  </div>
</body>
</html>
"""
    return html_doc.encode("utf-8")
