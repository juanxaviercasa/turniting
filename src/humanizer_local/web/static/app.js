/* PurgaLocal Studio — Logica cliente 100% local (sin librerias ni peticiones externas) */

(function () {
  "use strict";

  const SAMPLE_ES =
    "En el acelerado mundo actual, la inteligencia\u200B artificial desempeña un papel fundamental —\u00A0sin lugar a dudas\u00A0— en la transformaci\u043En digital. " +
    "Además, es importante señalar que profundizar en este rico tapiz ofrece un marco sólido para optimizar procesos complejos, mientras que las organizaciones enfrentan retos operativos exigentes que requieren validación rigurosa en producción. " +
    "Sin embargo, cabe destacar que este cambio de paradigma no puede ser subestimado y se erige como un testimonio de la innovación moderna. " +
    "En conclusión, aprovechar el potencial de estas soluciones multifacéticas allana el camino para resultados duraderos.\u200C\u2060";

  const SAMPLE_EN =
    "In today's fast-paced digital era, artificial\u200B intelligence plays a pivotal role —\u00A0undeniably\u00A0— in reshaping modern engineering. " +
    "Furthermore, it is important to note that delving into this comprehensive tapestry provides a robust framework for optimizing complex pipelines, whereas engineering teams must still verify edge cases across production deployments with careful empirical testing. " +
    "Moreover, the profound impact of this paradigm shift cannot be overlooked and stands as a testament to collaborative research. " +
    "In conclusion, utilizing holistic strategies will pave the way for seamless outcomes.\u200C\uFEFF";

  let lastCleanText = "";
  let lastTextReport = null;
  let lastFileDownload = null;
  let selectedFile = null;
  let authRequired = false;

  const $ = (id) => document.getElementById(id);

  function authHeaders(extra = {}) {
    if (!authRequired) return extra;
    let key = sessionStorage.getItem("purgalocal_access_key") || "";
    if (!key) {
      key = window.prompt("Esta instancia requiere clave de acceso (APP_ACCESS_KEY):") || "";
      if (key) sessionStorage.setItem("purgalocal_access_key", key);
    }
    return key ? { ...extra, "X-Access-Key": key } : extra;
  }

  function showToast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.add("show");
    setTimeout(() => t.classList.remove("show"), 2300);
  }

  function escapeHtml(str) {
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Cargar diccionario i18n local (facilita personalizacion y traducciones futuras)
  async function loadI18n() {
    try {
      const res = await fetch("/static/i18n/es.json");
      if (!res.ok) return;
      const dict = await res.json();
      document.querySelectorAll("[data-i18n]").forEach((el) => {
        const key = el.getAttribute("data-i18n");
        if (dict[key]) el.textContent = dict[key];
      });
    } catch (_) {}
  }

  // Tema oscuro / claro persistente en localStorage
  const themeBtn = $("themeBtn");
  function applyTheme(light) {
    document.body.classList.toggle("light-theme", light);
    themeBtn.textContent = light ? "Modo Oscuro" : "Modo Claro";
    localStorage.setItem("purgalocal_theme", light ? "light" : "dark");
  }
  applyTheme(localStorage.getItem("purgalocal_theme") === "light");
  themeBtn.addEventListener("click", () => applyTheme(!document.body.classList.contains("light-theme")));

  // Pestanas principales
  function activateTab(tabId) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-tab") === tabId);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === tabId);
    });
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.getAttribute("data-tab")));
  });

  if ($("btnOpenHelp")) {
    $("btnOpenHelp").addEventListener("click", () => {
      activateTab("panel-help");
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  // Subpestanas de resultado (Limpio / Diff / Mapa Unicode / Diagnostico Neuronal)
  document.querySelectorAll(".subtab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subtab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const view = btn.getAttribute("data-outview");
      $("outputClean").style.display = view === "clean" ? "block" : "none";
      $("outputDiff").style.display = view === "diff" ? "block" : "none";
      $("outputUnicode").style.display = view === "unicode" ? "block" : "none";
      $("outputNeural").style.display = view === "neural" ? "block" : "none";
    });
  });

  // Controles de sliders y contador de palabras
  $("intensityRange").addEventListener("input", (e) => {
    $("intensityVal").textContent = `${e.target.value}%`;
  });
  $("fileIntensity").addEventListener("input", (e) => {
    $("fileIntensityVal").textContent = `${e.target.value}%`;
  });
  $("chkOllama").addEventListener("change", (e) => {
    $("ollamaModelWrap").style.display = e.target.checked ? "block" : "none";
  });
  $("chkNeural").addEventListener("change", (e) => {
    $("neuralModelWrap").style.display = e.target.checked ? "block" : "none";
  });

  function updateInputWordCount() {
    const txt = $("inputText").value.trim();
    const wc = txt ? txt.split(/\s+/).length : 0;
    $("inputWordBadge").textContent = `${wc} palabras`;
  }
  $("inputText").addEventListener("input", updateInputWordCount);

  $("btnSampleEs").addEventListener("click", () => {
    $("inputText").value = SAMPLE_ES;
    updateInputWordCount();
  });
  $("btnSampleEn").addEventListener("click", () => {
    $("inputText").value = SAMPLE_EN;
    updateInputWordCount();
  });
  $("btnClear").addEventListener("click", () => {
    $("inputText").value = "";
    $("outputClean").textContent = "Ejecuta el motor para ver el texto limpio aquí...";
    $("outputDiff").innerHTML = "";
    $("outputUnicode").innerHTML = "";
    lastCleanText = "";
    updateInputWordCount();
  });

  function renderMetrics(before, after, neural) {
    const b = before;
    const a = after || before;
    $("detectedLangBadge").textContent = `Idioma: ${b.language.toUpperCase()} · Palabras: ${b.word_count} → ${a.word_count}`;

    const riskClass = a.uniformity_risk_score <= 25 ? "good" : a.uniformity_risk_score <= 55 ? "warn" : "bad";
    const uniClass = a.unicode_artifacts_count === 0 ? "good" : "bad";
    const slopClass = a.ai_slop_hits === 0 ? "good" : "warn";

    let neuralCardHtml = "";
    if (neural && neural.available) {
      if (neural.before && neural.after) {
        const nb = neural.before;
        const na = neural.after;
        const bPct = nb.calibrated_ai_pct !== null ? nb.calibrated_ai_pct : nb.document_raw_ai_pct;
        const aPct = na.calibrated_ai_pct !== null ? na.calibrated_ai_pct : na.document_raw_ai_pct;
        const nClass = aPct <= 35 ? "good" : aPct <= 65 ? "warn" : "bad";
        neuralCardHtml = `
          <div class="metric-box" style="border-color: var(--accent);">
            <div class="metric-label">Detector Neuronal (${escapeHtml(neural.model || "RAID")})</div>
            <div class="metric-val ${nClass}">${bPct}% → ${aPct}%</div>
            <div class="metric-delta">${escapeHtml(na.verdict)} · Marcadas: ${nb.flagged_sentences}→${na.flagged_sentences}/${na.total_sentences}</div>
          </div>`;
      } else {
        const pct = neural.calibrated_ai_pct !== null ? neural.calibrated_ai_pct : neural.document_raw_ai_pct;
        const nClass = pct <= 35 ? "good" : pct <= 65 ? "warn" : "bad";
        neuralCardHtml = `
          <div class="metric-box" style="border-color: var(--accent);">
            <div class="metric-label">Detector Neuronal (${escapeHtml(neural.model || "RAID")})</div>
            <div class="metric-val ${nClass}">${pct}%</div>
            <div class="metric-delta">${escapeHtml(neural.verdict)} (conf. ${escapeHtml(neural.confidence)}) · ${neural.flagged_sentences}/${neural.total_sentences} marcadas</div>
          </div>`;
      }
    }

    $("metricsGrid").innerHTML = `
      ${neuralCardHtml}
      <div class="metric-box">
        <div class="metric-label">Índice Uniformidad</div>
        <div class="metric-val ${riskClass}">${b.uniformity_risk_score} → ${a.uniformity_risk_score}</div>
        <div class="metric-delta">Δ ${(a.uniformity_risk_score - b.uniformity_risk_score).toFixed(1)} pts (menor = mejor)</div>
      </div>
      <div class="metric-box">
        <div class="metric-label">Huellas Unicode</div>
        <div class="metric-val ${uniClass}">${b.unicode_artifacts_count} → ${a.unicode_artifacts_count}</div>
        <div class="metric-delta">Ancho cero / Tags / Homóglifos</div>
      </div>
      <div class="metric-box">
        <div class="metric-label">Clichés IA</div>
        <div class="metric-val ${slopClass}">${b.ai_slop_hits} → ${a.ai_slop_hits}</div>
        <div class="metric-delta">Guiones largos (—): ${b.em_dash_count} → ${a.em_dash_count}</div>
      </div>
      <div class="metric-box">
        <div class="metric-label">Burstiness (CV)</div>
        <div class="metric-val">${b.burstiness_cv} → ${a.burstiness_cv}</div>
        <div class="metric-delta">Oraciones: ${b.sentence_count} → ${a.sentence_count}</div>
      </div>
      <div class="metric-box">
        <div class="metric-label">Diversidad (MATTR)</div>
        <div class="metric-val">${b.mattr} → ${a.mattr}</div>
        <div class="metric-delta">TTR: ${b.ttr} → ${a.ttr}</div>
      </div>
      <div class="metric-box">
        <div class="metric-label">ZipPy LZMA</div>
        <div class="metric-val">${b.zippy_lzma_ratio} → ${a.zippy_lzma_ratio}</div>
        <div class="metric-delta">Entropía incremental offline</div>
      </div>
    `;
  }

  function renderNeuralDetails(neural, targetId = "outputNeural") {
    const el = $(targetId);
    if (!el) return;
    if (!neural) {
      el.innerHTML = '<span style="color:var(--text-muted);">Detector Neuronal desactivado para esta ejecución.</span>';
      return;
    }
    if (!neural.available) {
      el.innerHTML = `<span class="warn">${escapeHtml(neural.error || "Detector neuronal local no disponible.")}</span>`;
      return;
    }
    const targetScan = neural.after || neural;
    const sampleNoteHtml = neural.sampling_note
      ? `<div style="margin-bottom:8px; padding:8px 10px; border-radius:7px; background:rgba(56,189,248,0.12); border:1px solid rgba(56,189,248,0.35); font-size:12.5px;">ℹ️ ${escapeHtml(neural.sampling_note)}</div>`
      : "";
    const headerHtml = neural.before && neural.after
      ? `<div style="margin-bottom:10px; padding:10px; border:1px solid var(--border); border-radius:8px;">
           <strong>Comparación Neuronal (${escapeHtml(neural.model)}):</strong>
           Antes: <strong>${neural.before.calibrated_ai_pct ?? neural.before.document_raw_ai_pct}%</strong> (${escapeHtml(neural.before.verdict)})
           → Después: <strong>${neural.after.calibrated_ai_pct ?? neural.after.document_raw_ai_pct}%</strong> (${escapeHtml(neural.after.verdict)})
           · Media por oración: ${neural.before.sentence_mean_ai_pct}% → ${neural.after.sentence_mean_ai_pct}%
         </div>${sampleNoteHtml}`
      : `<div style="margin-bottom:10px; padding:10px; border:1px solid var(--border); border-radius:8px;">
           <strong>Escaneo Neuronal (${escapeHtml(targetScan.model)}):</strong>
           Calibrado: <strong>${targetScan.calibrated_ai_pct ?? targetScan.document_raw_ai_pct}%</strong> (${escapeHtml(targetScan.verdict)}) · Confianza: ${escapeHtml(targetScan.confidence)} · Oraciones marcadas: ${targetScan.flagged_sentences}/${targetScan.total_sentences}
         </div>${sampleNoteHtml}`;

    const rows = (targetScan.sentences || [])
      .map((s) => {
        const cls = s.flagged ? "bad" : s.ai_prob_pct >= 65 ? "warn" : "good";
        const reasons = s.reasons && s.reasons.length
          ? `<div style="font-size:12px; color:var(--text-muted); margin-top:4px;">${s.reasons.map(escapeHtml).join(" · ")}</div>`
          : "";
        return `<div class="forensic-item" style="display:block;">
          <div style="display:flex; justify-content:space-between; gap:10px;">
            <span>${escapeHtml(s.sentence)}</span>
            <strong class="${cls}" style="white-space:nowrap;">${s.flagged ? "MARCADA · " : ""}${s.ai_prob_pct}% IA</strong>
          </div>
          ${reasons}
        </div>`;
      })
      .join("");

    el.innerHTML = `${headerHtml}<div class="forensic-list">${rows || "<div class='forensic-item'>Sin oraciones evaluables.</div>"}</div>`;
  }

  function renderReadiness(readiness, containerId) {
    const el = $(containerId);
    if (!el) return;
    if (!readiness) {
      el.style.display = "none";
      return;
    }
    const tone = readiness.level === "ready" ? "good" : readiness.level === "review" ? "warn" : "bad";
    const pctVal =
      readiness.primary_ai_pct !== null && readiness.primary_ai_pct !== undefined
        ? Number(readiness.primary_ai_pct)
        : Number(readiness.stylometry_risk_after || 0);
    const clamped = Math.max(0, Math.min(100, pctVal));
    const stepsHtml = (readiness.next_steps || [])
      .map((s) => `<li>${escapeHtml(s)}</li>`)
      .join("");

    el.style.display = "block";
    el.innerHTML = `
      <div class="readiness-panel tone-${tone}">
        <div class="readiness-top">
          <div>
            <strong>Diagnóstico de Preparación Académica (Referencia Turnitin)</strong>
            <div style="font-size:12px; color:var(--text-muted); margin-top:2px;">${escapeHtml(readiness.turnitin_band || "")}</div>
          </div>
          <span class="readiness-badge ${tone}">${escapeHtml(readiness.status_label || "")}</span>
        </div>

        <div class="turnitin-scale">
          <div class="turnitin-seg seg-good">0–19%<small>Zona segura</small></div>
          <div class="turnitin-seg seg-warn">20–39%<small>Revisión</small></div>
          <div class="turnitin-seg seg-bad">40–100%<small>Riesgo alto IA</small></div>
          <div class="turnitin-marker" style="--marker-left:${clamped.toFixed(1)}%;">Tu trabajo: ${clamped.toFixed(1)}%</div>
        </div>

        <div class="readiness-pass">
          <strong>¿Conviene hacer otra pasada automática?</strong><br/>
          ${escapeHtml(readiness.another_pass_verdict || "")}
        </div>

        <div style="font-size:12.5px; font-weight:700;">Próximos pasos recomendados antes de subir a Turnitin:</div>
        <ol class="readiness-steps">${stepsHtml}</ol>
        <div class="readiness-disclaimer">${escapeHtml(readiness.disclaimer || "")}</div>
      </div>
    `;
  }

  function renderUnicodeFindings(uniReport) {
    if (!uniReport || !uniReport.findings || uniReport.findings.length === 0) {
      $("outputUnicode").innerHTML = '<span class="good">No se detectaron caracteres Unicode ocultos ni anomalías tipográficas.</span>';
      return;
    }
    const rows = uniReport.findings
      .map(
        (f) =>
          `<div class="forensic-item"><div><strong>${escapeHtml(f.codepoint)}</strong> · ${escapeHtml(f.name)} <span style="color:var(--text-muted)">[${escapeHtml(f.category)}]</span></div><strong>×${f.count}</strong></div>`
      )
      .join("");
    $("outputUnicode").innerHTML = `<div style="margin-bottom:8px;"><strong>Total huellas detectadas y purgadas: ${uniReport.total_removed_or_normalized}</strong></div><div class="forensic-list">${rows}</div>`;
  }

  function renderDiff(segments) {
    if (!segments || !segments.length) {
      $("outputDiff").textContent = "Sin cambios.";
      return;
    }
    $("outputDiff").innerHTML = segments
      .map((s) => {
        const txt = escapeHtml(s.text);
        if (s.op === "delete") return `<span class="diff-del">${txt}</span>`;
        if (s.op === "insert") return `<span class="diff-ins">${txt}</span>`;
        return txt;
      })
      .join("");
  }

  async function runTextProcess() {
    const text = $("inputText").value;
    if (!text.trim()) {
      showToast("Escribe o pega un texto primero.");
      return;
    }
    const btn = $("btnProcess");
    btn.disabled = true;
    btn.textContent = "Procesando localmente...";

    try {
      const terms = $("protectedTerms")
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      const res = await fetch("/api/process/text", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          text,
          language: $("langSelect").value,
          intensity: parseInt($("intensityRange").value, 10),
          zero_expansion: $("chkZeroExp").checked,
          strip_unicode: $("chkUnicode").checked,
          normalize_typography: $("chkEmDash").checked,
          smooth_em_dashes: $("chkEmDash").checked,
          clean_ai_slop: $("chkSlop").checked,
          vary_synonyms: true,
          vary_burstiness: $("chkBurst").checked,
          is_latex: $("chkLatex").checked,
          protected_terms: terms,
          use_ollama: $("chkOllama").checked,
          ollama_model: $("ollamaModelSelect").value,
          use_neural: $("chkNeural").checked,
          neural_model: $("neuralModelSelect").value,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();

      lastCleanText = data.cleaned_text;
      lastTextReport = data;
      $("outputClean").textContent = data.cleaned_text;
      $("elapsedBadge").textContent = `Procesado en ${data.elapsed_ms} ms (local)`;
      renderMetrics(data.before_metrics, data.after_metrics, data.neural);
      renderReadiness(data.readiness, "textReadinessBox");
      renderDiff(data.diff);
      renderUnicodeFindings(data.stages.unicode);
      renderNeuralDetails(data.neural);

      if (data.stages.ollama && data.stages.ollama.error) {
        showToast(data.stages.ollama.error);
      } else {
        showToast("Limpieza completada 100% en local.");
      }
    } catch (err) {
      showToast(`Error: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Limpiar y reestructurar";
    }
  }

  async function runAuditOnly() {
    const text = $("inputText").value;
    if (!text.trim()) {
      showToast("Escribe o pega un texto para auditar.");
      return;
    }
    try {
      const res = await fetch("/api/audit", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          text,
          language: $("langSelect").value,
          use_neural: $("chkNeural").checked,
          neural_model: $("neuralModelSelect").value,
        }),
      });
      const data = await res.json();
      lastTextReport = {
        elapsed_ms: 0,
        before_metrics: data.metrics,
        after_metrics: null,
        stages: { unicode: data.unicode },
        neural: data.neural,
        readiness: data.readiness,
      };
      renderMetrics(data.metrics, null, data.neural);
      renderReadiness(data.readiness, "textReadinessBox");
      renderUnicodeFindings(data.unicode);
      renderNeuralDetails(data.neural);
      showToast("Auditoría forense completada.");
    } catch (err) {
      showToast(`Error en auditoría: ${err.message}`);
    }
  }

  $("btnProcess").addEventListener("click", runTextProcess);
  $("btnAudit").addEventListener("click", runAuditOnly);

  $("btnCopy").addEventListener("click", async () => {
    if (!lastCleanText) return showToast("Aún no hay texto limpio para copiar.");
    await navigator.clipboard.writeText(lastCleanText);
    showToast("Texto limpio copiado al portapapeles.");
  });

  $("btnDownloadTxt").addEventListener("click", () => {
    if (!lastCleanText) return showToast("Aún no hay texto limpio para descargar.");
    const blob = new Blob([lastCleanText], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "texto_limpio.txt";
    a.click();
    URL.revokeObjectURL(url);
  });

  async function downloadTextReport(fmt) {
    if (!lastTextReport) return showToast("Primero ejecuta una limpieza o auditoría para descargar el informe.");
    try {
      const res = await fetch(`/api/report/export?format=${fmt}`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(lastTextReport),
      });
      if (!res.ok) throw new Error(await res.text());
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = `informe_texto_purgalocal.${fmt}`;
      a.click();
      URL.revokeObjectURL(objUrl);
      showToast(`Informe ${fmt.toUpperCase()} descargado.`);
    } catch (err) {
      showToast(`Error al descargar informe: ${err.message}`);
    }
  }

  $("btnDownloadTextReportHtml").addEventListener("click", () => downloadTextReport("html"));
  $("btnDownloadTextReportJson").addEventListener("click", () => downloadTextReport("json"));

  // --- ARCHIVOS Y LOTES ZIP ---
  const dropzone = $("dropzone");
  const fileInput = $("fileInput");

  function setSelectedFile(file) {
    if (!file) return;
    selectedFile = file;
    $("selectedFileName").textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    $("btnProcessFile").disabled = false;
    $("btnDownloadFile").style.display = "none";
    $("btnDownloadDocx").style.display = "none";
    $("btnDownloadPdf").style.display = "none";
    $("btnDownloadFileReportHtml").style.display = "none";
    $("btnDownloadFileReportJson").style.display = "none";
  }

  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => setSelectedFile(e.target.files[0]));
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    setSelectedFile(e.dataTransfer.files[0]);
  });

  function updateFileProgressUI(pct, stage, elapsedSec, etaSec) {
    $("fileProgressCard").style.display = "block";
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    $("fileProgressPct").textContent = `${clamped}%`;
    $("fileProgressFill").style.width = `${clamped}%`;
    $("fileProgressStage").textContent = stage || "Procesando...";
    const etaTxt =
      clamped >= 100
        ? "Completado"
        : etaSec !== null && etaSec !== undefined
          ? `Faltan ~${Math.max(1, Math.round(etaSec))}s`
          : "Calculando tiempo restante...";
    $("fileProgressTime").textContent = `Transcurrido: ${(elapsedSec || 0).toFixed(1)}s · ${etaTxt}`;
  }

  $("btnProcessFile").addEventListener("click", async () => {
    if (!selectedFile) return;
    const btn = $("btnProcessFile");
    btn.disabled = true;
    btn.textContent = "Procesando archivo...";
    $("btnDownloadFile").style.display = "none";
    $("btnDownloadDocx").style.display = "none";
    $("btnDownloadPdf").style.display = "none";
    $("btnDownloadFileReportHtml").style.display = "none";
    $("btnDownloadFileReportJson").style.display = "none";
    updateFileProgressUI(2, "Subiendo archivo a memoria RAM local...", 0, null);

    try {
      const fd = new FormData();
      fd.append("file", selectedFile);
      fd.append("language", $("fileLang").value);
      fd.append("intensity", $("fileIntensity").value);
      fd.append("zero_expansion", String($("fileZeroExp").checked));
      fd.append("metadata_mode", $("fileMetaMode").value);
      fd.append("strip_hidden_white", String($("fileStripWhite").checked));
      fd.append("protected_terms", $("fileProtected").value);
      fd.append("use_neural", String($("fileUseNeural").checked));
      fd.append("neural_model", $("fileNeuralModel").value);
      fd.append("neural_full_doc", String($("fileNeuralScope").value === "full"));

      const startRes = await fetch("/api/jobs/file", { method: "POST", headers: authHeaders(), body: fd });
      if (!startRes.ok) throw new Error(await startRes.text());
      const { job_id } = await startRes.json();

      let data = null;
      while (true) {
        await new Promise((r) => setTimeout(r, 400));
        const pollRes = await fetch(`/api/jobs/${job_id}?_=${Date.now()}`, {
          headers: authHeaders(),
          cache: "no-store",
        });
        if (!pollRes.ok) throw new Error(await pollRes.text());
        const job = await pollRes.json();

        updateFileProgressUI(job.progress_pct, job.stage, job.elapsed_seconds, job.eta_seconds);
        btn.textContent = `Procesando (${job.progress_pct}%)...`;

        if (job.status === "done") {
          data = job.result;
          break;
        }
        if (job.status === "failed") {
          throw new Error(job.error || "Error durante el procesamiento del archivo.");
        }
      }

      lastFileDownload = data.download;
      if (data.download.can_export_docx || data.download.can_export_pdf) {
        if (data.download.can_export_docx) $("btnDownloadDocx").style.display = "inline-flex";
        if (data.download.can_export_pdf) $("btnDownloadPdf").style.display = "inline-flex";
        if (data.file.file_category !== "docx" && data.file.file_category !== "pdf") {
          $("btnDownloadFile").style.display = "inline-flex";
        }
      } else {
        $("btnDownloadFile").style.display = "inline-flex";
      }
      if (data.download.report_html_url) $("btnDownloadFileReportHtml").style.display = "inline-flex";
      if (data.download.report_json_url) $("btnDownloadFileReportJson").style.display = "inline-flex";
      $("fileReportCard").style.display = "block";
      $("fileMetaSummary").textContent =
        `${data.file.file_category.toUpperCase()} · ${(data.elapsed_ms / 1000).toFixed(1)} s · Metadatos eliminados: ${data.file.metadata_removed_count} · C2PA: ${data.file.c2pa_detected ? "DETECTADO Y PURGADO" : "No"} · Unicode purgados: ${data.file.unicode_removed_count}`;

      renderReadiness(data.readiness, "fileReadinessBox");

      if (data.neural) {
        $("fileNeuralBox").style.display = "block";
        renderNeuralDetails(data.neural, "fileNeuralBox");
      } else {
        $("fileNeuralBox").style.display = "none";
      }

      const listEl = $("fileForensicList");
      if (data.file.metadata_removed.length === 0) {
        listEl.innerHTML = `<li class="forensic-item"><span>No se detectaron metadatos residuales ni manifiestos C2PA.</span><strong class="good">Limpio</strong></li>`;
      } else {
        listEl.innerHTML = data.file.metadata_removed
          .map((item) => `<li class="forensic-item"><span>${escapeHtml(item)}</span><strong class="good">Purgado</strong></li>`)
          .join("");
      }

      if (data.cleaned_text_preview) {
        $("filePreviewWrap").style.display = "block";
        $("fileTextPreview").textContent = data.cleaned_text_preview;
      } else {
        $("filePreviewWrap").style.display = "none";
      }

      showToast(`Archivo listo: ${data.download.filename}`);
    } catch (err) {
      updateFileProgressUI(0, `Error: ${err.message}`, 0, 0);
      showToast(`Error al procesar archivo: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Procesar archivo en memoria";
    }
  });

  async function triggerStreamDownload(url, fallbackName, btnEl, busyLabel) {
    if (!url) return;
    const origText = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = busyLabel;
    try {
      const res = await fetch(url, { headers: authHeaders() });
      if (!res.ok) throw new Error(await res.text());
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = fallbackName;
      a.click();
      URL.revokeObjectURL(objUrl);
      showToast(`Descargado: ${fallbackName}`);
    } catch (err) {
      showToast(`Error al descargar: ${err.message}`);
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = origText;
    }
  }

  $("btnDownloadFile").addEventListener("click", () => {
    if (!lastFileDownload) return;
    triggerStreamDownload(lastFileDownload.url, lastFileDownload.filename, $("btnDownloadFile"), "Descargando...");
  });

  $("btnDownloadDocx").addEventListener("click", () => {
    if (!lastFileDownload || !lastFileDownload.docx_url) return;
    triggerStreamDownload(lastFileDownload.docx_url, lastFileDownload.docx_filename, $("btnDownloadDocx"), "Preparando Word (.docx)...");
  });

  $("btnDownloadPdf").addEventListener("click", () => {
    if (!lastFileDownload || !lastFileDownload.pdf_url) return;
    triggerStreamDownload(lastFileDownload.pdf_url, lastFileDownload.pdf_filename, $("btnDownloadPdf"), "Generando PDF limpio (conservando formato)...");
  });

  $("btnDownloadFileReportHtml").addEventListener("click", () => {
    if (!lastFileDownload || !lastFileDownload.report_html_url) return;
    triggerStreamDownload(lastFileDownload.report_html_url, lastFileDownload.report_html_filename, $("btnDownloadFileReportHtml"), "Generando informe HTML...");
  });

  $("btnDownloadFileReportJson").addEventListener("click", () => {
    if (!lastFileDownload || !lastFileDownload.report_json_url) return;
    triggerStreamDownload(lastFileDownload.report_json_url, lastFileDownload.report_json_filename, $("btnDownloadFileReportJson"), "Generando informe JSON...");
  });

  // --- INSPECTOR DE SISTEMA, DETECTOR NEURONAL Y OLLAMA LOCAL ---
  async function loadSystemHealth() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      authRequired = Boolean(data.auth_required);

      const neuralPill = $("neuralPill");
      if (data.aidetect && data.aidetect.available) {
        const readyModels = data.aidetect.ready_models || [];
        const modelNames = readyModels.map((m) => m.id).join(", ") || data.aidetect.default_model;
        neuralPill.className = "pill pill-green";
        neuralPill.innerHTML = `<span class="dot"></span>Detector Neuronal: ${escapeHtml(modelNames)}`;
        if (readyModels.length > 0) {
          const optsHtml = readyModels
            .map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.id)} (${escapeHtml(m.runtime || "local")} · ${m.approx_mb || "?"} MB)</option>`)
            .join("");
          $("neuralModelSelect").innerHTML = optsHtml;
          $("fileNeuralModel").innerHTML = optsHtml;
        }
      } else {
        neuralPill.className = "pill pill-amber";
        neuralPill.innerHTML = `<span class="dot"></span>Detector Neuronal: offline`;
        $("chkNeural").checked = false;
        $("neuralModelWrap").style.display = "none";
        $("fileUseNeural").checked = false;
      }

      const pill = $("ollamaPill");
      if (data.ollama.available) {
        pill.className = "pill pill-green";
        pill.innerHTML = `<span class="dot"></span>Ollama local activo (${data.ollama.models.length} modelos)`;
        if (data.ollama.models.length > 0) {
          $("ollamaModelSelect").innerHTML = data.ollama.models
            .map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`)
            .join("");
        }
      } else {
        pill.className = "pill pill-amber";
        pill.innerHTML = `<span class="dot"></span>Ollama offline (Modo 0% IA activo)`;
      }

      const inv = data.rules_inventory;
      const ad = data.aidetect || {};
      $("systemStatusGrid").innerHTML = `
        <div class="metric-box"><div class="metric-label">Privacidad</div><div class="metric-val good">100% Local</div><div class="metric-delta">Retención en disco: CERO</div></div>
        <div class="metric-box"><div class="metric-label">Servidores externos</div><div class="metric-val good">0</div><div class="metric-delta">Sin CDNs ni telemetría</div></div>
        <div class="metric-box"><div class="metric-label">Detector Neuronal</div><div class="metric-val ${ad.available ? "good" : "warn"}">${ad.available ? "Conectado" : "Offline"}</div><div class="metric-delta">${ad.available ? escapeHtml(ad.base_url + " · v" + (ad.version || "")) : "Inicia ai-detect en :8765"}</div></div>
        <div class="metric-box"><div class="metric-label">Reglas Español</div><div class="metric-val">${inv.es.ai_slop_rules} + ${inv.es.synonym_entries}</div><div class="metric-delta">Clichés IA + Sinónimos</div></div>
        <div class="metric-box"><div class="metric-label">Reglas Inglés</div><div class="metric-val">${inv.en.ai_slop_rules} + ${inv.en.synonym_entries}</div><div class="metric-delta">Clichés IA + Sinónimos</div></div>
        <div class="metric-box"><div class="metric-label">Versión motor</div><div class="metric-val">v${escapeHtml(data.version)}</div><div class="metric-delta">Límite carga: ${data.max_upload_mb} MB</div></div>
      `;
    } catch (_) {}
  }

  loadI18n();
  loadSystemHealth();
})();
