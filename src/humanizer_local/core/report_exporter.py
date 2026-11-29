"""Generador 100% local de informes forenses y neuronales descargables (HTML imprimible y JSON)."""

from __future__ import annotations

from datetime import datetime
import html
import json
from typing import Any


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def build_report_json_bytes(report: dict[str, Any]) -> bytes:
    """Serializa el reporte completo (sin buffers binarios) en JSON legible UTF-8."""
    sanitized = {k: v for k, v in report.items() if k != "download"}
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

    meta_removed = list(file_info.get("metadata_removed") or [])
    meta_count = int(file_info.get("metadata_removed_count") or len(meta_removed))
    uni_count = int(
        file_info.get("unicode_removed_count")
        or (report.get("stages") or {}).get("unicode", {}).get("total_removed_or_normalized")
        or 0
    )
    c2pa_txt = "DETECTADO Y PURGADO" if file_info.get("c2pa_detected") else "No detectado"

    # Resumen neuronal (si estuvo activo)
    neural_kpi_val = "No ejecutado"
    neural_kpi_sub = "Solo auditoría forense y estilométrica"
    neural_section_html = ""

    if neural and neural.get("available"):
        nb = neural.get("before") or {}
        na = neural.get("after") or {}
        target = na or nb
        model_name = neural.get("model") or target.get("model") or "local"
        if nb and na:
            b_pct = nb.get("ai_prob_pct", 0)
            a_pct = na.get("ai_prob_pct", 0)
            delta = round(float(a_pct) - float(b_pct), 1)
            sign = "+" if delta > 0 else ""
            neural_kpi_val = f"{b_pct}% → {a_pct}%"
            neural_kpi_sub = f"{model_name} ({sign}{delta} pts · {na.get('verdict_es', '')})"
        else:
            neural_kpi_val = f"{target.get('ai_prob_pct', 0)}%"
            neural_kpi_sub = f"{model_name} ({target.get('verdict_es', '')})"

        sample_note = ""
        if target.get("sampling_note"):
            sample_note = f"<p class='note'>{_esc(target['sampling_note'])}</p>"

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

    # Tabla estilométrica Antes -> Después
    stylo_section_html = ""
    if before_m:
        metrics_def = [
            ("Índice de uniformidad (riesgo 0-100)", "uniformity_risk_score", ""),
            ("Palabras totales", "word_count", ""),
            ("Clichés de IA (Wikipedia Signs)", "ai_slop_hits", ""),
            ("Huellas Unicode invisibles/anómalas", "unicode_anomalies", ""),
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
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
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
      <div class="kpi"><div class="kpi-label">Riesgo Estilométrico</div><div class="kpi-val">{_esc(risk_kpi)}</div><div class="kpi-sub">Menor = más natural</div></div>
      <div class="kpi"><div class="kpi-label">Detector Neuronal</div><div class="kpi-val">{_esc(neural_kpi_val)}</div><div class="kpi-sub">{_esc(neural_kpi_sub)}</div></div>
      <div class="kpi"><div class="kpi-label">Unicode Purgados</div><div class="kpi-val">{uni_count}</div><div class="kpi-sub">Ancho cero / Tags / Homóglifos</div></div>
      <div class="kpi"><div class="kpi-label">Metadatos / C2PA</div><div class="kpi-val">{meta_count}</div><div class="kpi-sub">C2PA: {_esc(c2pa_txt)}</div></div>
    </div>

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
      <h2>Guía rápida: cómo leer este informe y usar PurgaLocal Studio</h2>
      <ul style="margin:0; padding-left:18px; font-size:13px; color:var(--muted); display:grid; gap:6px;">
        <li><strong>Dos motores integrados:</strong> <em>PurgaLocal Studio</em> (<code>:8000</code>) realiza la limpieza forense (Unicode, metadatos, texto blanco, clichés IA y exportación limpia a Word/PDF), mientras <em>ai-detect</em> (<code>:8765</code>, 100 % offline) aporta la puntuación neuronal <em>Antes → Después</em>.</li>
        <li><strong>Intensidad de limpieza (0–100 %):</strong> <code>0 %</code> solo purga huellas técnicas/metadatos sin tocar palabras; <code>65 %</code> (recomendado) ofrece equilibrio académico eliminando clichés IA y variando ritmo sin alterar el sentido; <code>85–100 %</code> aplica máxima variación léxica determinística.</li>
        <li><strong>Cómo leer el semáforo neuronal:</strong> <span class="badge good">Verde (&lt;55 %)</span> redacción natural; <span class="badge warn">Ámbar (55–74 %)</span> ritmo algo uniforme; <span class="badge bad">Rojo (&ge;75 %)</span> prioridad de revisión manual o reescritura asistida.</li>
        <li><strong>Nota de idioma del detector neuronal:</strong> el modelo local <code>gpttrace-150m</code> está calibrado para inglés, por lo que en tesis en español puede marcar alto carátulas en MAYÚSCULAS o encabezados formales. Prioriza siempre los párrafos narrativos del cuerpo del documento.</li>
        <li><strong>Cómo bajar aún más el porcentaje de IA:</strong> reformula únicamente los párrafos marcados en rojo conservando citas y datos, sube la intensidad a <code>80–90 %</code>, o usa el modo híbrido con <strong>Ollama local</strong> / agente IA conectado por <strong>MCP</strong>.</li>
      </ul>
    </section>

    <footer>Generado 100% en local por PurgaLocal Studio · Cero servidores externos · Cero retención en disco.</footer>
  </div>
</body>
</html>
"""
    return html_doc.encode("utf-8")
