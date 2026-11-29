"""Capa 5 — Auditor estilometrico y de entropia 100% offline (Antes vs. Despues).

Inspirado en `thinkst/zippy` (entropia por compresion LZMA) y `craigtrim/pystylometry`:
- Calcula metricas matematicas reales y reproducibles sin llamadas a internet.
- Genera vista Diff palabra por palabra entre el texto original y el limpio.
"""

from __future__ import annotations

import difflib
import lzma
import math
import re
from dataclasses import dataclass
from typing import Any

from humanizer_local.core.rules_loader import detect_language, load_language_rules
from humanizer_local.core.unicode_forensics import audit_unicode_only

_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]?")
_WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9']+")
_TRIAD_RE = re.compile(
    r"\b[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{4,},\s+[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{4,},?\s+(?:y|and)\s+[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{4,}\b",
    re.IGNORECASE,
)


@dataclass
class StylometryMetrics:
    language: str
    word_count: int
    sentence_count: int
    avg_sentence_length: float
    sentence_length_sd: float
    burstiness_cv: float
    burstiness_index: float
    ttr: float
    mattr: float
    zippy_lzma_ratio: float
    ai_slop_hits: int
    ai_slop_matches: list[str]
    em_dash_count: int
    triad_count: int
    unicode_artifacts_count: int
    uniformity_risk_score: float  # 0..100 (menor = menos uniforme / mas natural)

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "word_count": self.word_count,
            "sentence_count": self.sentence_count,
            "avg_sentence_length": round(self.avg_sentence_length, 2),
            "sentence_length_sd": round(self.sentence_length_sd, 2),
            "burstiness_cv": round(self.burstiness_cv, 3),
            "burstiness_index": round(self.burstiness_index, 3),
            "ttr": round(self.ttr, 3),
            "mattr": round(self.mattr, 3),
            "zippy_lzma_ratio": round(self.zippy_lzma_ratio, 4),
            "ai_slop_hits": self.ai_slop_hits,
            "ai_slop_matches": self.ai_slop_matches[:15],
            "em_dash_count": self.em_dash_count,
            "triad_count": self.triad_count,
            "unicode_artifacts_count": self.unicode_artifacts_count,
            "uniformity_risk_score": round(self.uniformity_risk_score, 1),
        }


def _compute_mattr(words: list[str], window: int = 50) -> float:
    n = len(words)
    if n == 0:
        return 0.0
    if n <= window:
        return len(set(words)) / n
    ratios: list[float] = []
    for i in range(0, n - window + 1):
        chunk = words[i : i + window]
        ratios.append(len(set(chunk)) / window)
    return sum(ratios) / len(ratios)


def _compute_zippy_ratio(text: str, seed_corpus: str) -> float:
    """Razon de compresion incremental LZMA (inspirada en thinkst/zippy).

    Mide cuantos bytes nuevos aporta el texto sobre un corpus semilla de estilo LLM.
    Valores mas altos indican mayor novedad lexica / menor previsibilidad frente al patron LLM.
    """
    raw = text.strip().encode("utf-8")
    if len(raw) < 20:
        return 0.5
    seed_bytes = seed_corpus.encode("utf-8")
    base_len = len(lzma.compress(seed_bytes))
    combined_len = len(lzma.compress(seed_bytes + b"\n" + raw))
    delta = max(0, combined_len - base_len)
    return delta / len(raw)


def analyze_text(text: str, language: str = "auto") -> StylometryMetrics:
    """Calcula un perfil estilometrico completo y verificable 100% offline."""
    lang = detect_language(text, language)
    rules = load_language_rules(lang)

    unicode_audit = audit_unicode_only(text)
    words = [w.lower() for w in _WORD_RE.findall(text)]
    word_count = len(words)

    sentences = [s.strip() for s in _SENTENCE_RE.findall(text) if len(_WORD_RE.findall(s)) > 0]
    sentence_count = len(sentences)

    lengths = [len(_WORD_RE.findall(s)) for s in sentences]
    if lengths:
        mean_len = sum(lengths) / len(lengths)
        variance = sum((x - mean_len) ** 2 for x in lengths) / len(lengths)
        sd_len = math.sqrt(variance)
        cv = sd_len / mean_len if mean_len > 0 else 0.0
        burst_idx = (sd_len - mean_len) / (sd_len + mean_len) if (sd_len + mean_len) > 0 else 0.0
    else:
        mean_len = 0.0
        sd_len = 0.0
        cv = 0.0
        burst_idx = 0.0

    ttr = (len(set(words)) / word_count) if word_count > 0 else 0.0
    mattr = _compute_mattr(words)
    zippy_ratio = _compute_zippy_ratio(text, rules.corpus_seed)

    slop_matches: list[str] = []
    for item in rules.ai_slop_patterns:
        pat = re.compile(item["pattern"], re.IGNORECASE)
        for m in pat.finditer(text):
            slop_matches.append(m.group(0).strip())

    em_dash_count = text.count("\u2014")
    triad_count = len(_TRIAD_RE.findall(text))

    # Puntaje estadistico compuesto transparente (0 = muy natural/variado, 100 = alta uniformidad/huellas)
    slop_per_100 = (len(slop_matches) / max(1, word_count)) * 100.0
    slop_penalty = min(40.0, slop_per_100 * 11.0)
    unicode_penalty = min(20.0, unicode_audit.total_removed_or_normalized * 4.0)
    em_dash_penalty = min(12.0, em_dash_count * 4.0)
    # Baja variacion en longitud de oraciones (CV < 0.45) incrementa uniformidad
    burstiness_penalty = max(0.0, min(16.0, (0.50 - cv) * 32.0)) if sentence_count >= 2 else 4.0
    # Baja entropia relativa en compresion LZMA incrementa uniformidad
    zippy_penalty = max(0.0, min(12.0, (0.58 - zippy_ratio) * 35.0))

    risk_score = max(0.0, min(100.0, slop_penalty + unicode_penalty + em_dash_penalty + burstiness_penalty + zippy_penalty))

    return StylometryMetrics(
        language=lang,
        word_count=word_count,
        sentence_count=sentence_count,
        avg_sentence_length=mean_len,
        sentence_length_sd=sd_len,
        burstiness_cv=cv,
        burstiness_index=burst_idx,
        ttr=ttr,
        mattr=mattr,
        zippy_lzma_ratio=zippy_ratio,
        ai_slop_hits=len(slop_matches),
        ai_slop_matches=slop_matches,
        em_dash_count=em_dash_count,
        triad_count=triad_count,
        unicode_artifacts_count=unicode_audit.total_removed_or_normalized,
        uniformity_risk_score=risk_score,
    )


def build_word_diff(before: str, after: str) -> list[dict[str, str]]:
    """Genera una lista estructurada de segmentos Diff ('equal', 'delete', 'insert') para UI."""
    before_tokens = re.findall(r"\S+|\s+", before)
    after_tokens = re.findall(r"\S+|\s+", after)
    matcher = difflib.SequenceMatcher(a=before_tokens, b=after_tokens, autojunk=False)

    segments: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            segments.append({"op": "equal", "text": "".join(before_tokens[i1:i2])})
        elif tag == "delete":
            segments.append({"op": "delete", "text": "".join(before_tokens[i1:i2])})
        elif tag == "insert":
            segments.append({"op": "insert", "text": "".join(after_tokens[j1:j2])})
        elif tag == "replace":
            segments.append({"op": "delete", "text": "".join(before_tokens[i1:i2])})
            segments.append({"op": "insert", "text": "".join(after_tokens[j1:j2])})
    return segments
