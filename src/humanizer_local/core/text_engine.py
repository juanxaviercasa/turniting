"""Capas 3 y 4A — Motor deterministico de limpieza anti-slop y variacion estructural.

0% IA generativa por defecto. Opera mediante etapas desacopladas y reproducibles:
1. Enmascaramiento de zonas protegidas (LaTeX, codigo, URLs, citas, terminos bloqueados).
2. Limpieza de patrones "AI-Slop" (inspirado en Wikipedia: Signs of AI writing / blader/humanizer).
3. Rotacion anti-repeticion de conectores discursivos.
4. Variacion lexica contextual con preservacion exacta de mayusculas, cola FIFO anti-repeticion
   y modo Cero Expansion (1:1 exacto en conteo de palabras).
5. Ajuste controlado de ritmo y burstiness (division de oraciones excesivamente largas o uniformes).
6. Limpiador de comentarios de codigo fuente con maquina de estados consciente de strings.
"""

from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from humanizer_local.core.masker import mask_protected_spans
from humanizer_local.core.rules_loader import LanguageRules, detect_language, load_language_rules

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÜÑ0-9@\"'(])")
_WORD_TOKEN_RE = re.compile(r"\b[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+\b")


@dataclass
class EngineOptions:
    language: str = "auto"
    intensity: int = 65  # 0..100
    zero_expansion: bool = False
    clean_ai_slop: bool = True
    vary_synonyms: bool = True
    vary_burstiness: bool = True
    strip_unicode: bool = True
    normalize_typography: bool = True
    smooth_em_dashes: bool = True
    protected_terms: list[str] = field(default_factory=list)
    is_latex: bool = False
    seed: int | None = None
    use_ollama: bool = False
    ollama_model: str | None = None


@dataclass
class TextTransformResult:
    transformed_text: str
    detected_language: str
    slop_replacements: int
    synonym_replacements: int
    burstiness_edits: int
    protected_spans_count: int
    matched_slop_examples: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "detected_language": self.detected_language,
            "slop_replacements": self.slop_replacements,
            "synonym_replacements": self.synonym_replacements,
            "burstiness_edits": self.burstiness_edits,
            "protected_spans_count": self.protected_spans_count,
            "matched_slop_examples": self.matched_slop_examples[:20],
        }


def _match_case(original: str, replacement: str) -> str:
    if not original or not replacement:
        return replacement
    if original.isupper() and len(original) > 1:
        return replacement.upper()
    if original[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement[0].lower() + replacement[1:]


def _intensity_probability(intensity: int) -> float:
    """Curva calibrada: baja intensidad es conservadora, alta intensidad maximiza ruptura n-gram."""
    clamped = max(0, min(100, intensity))
    if clamped == 0:
        return 0.0
    # Curva suave entre 0.05 y 0.92
    ratio = clamped / 100.0
    return min(0.92, 0.08 + 0.84 * (ratio ** 1.25))


def _apply_ai_slop_rules(
    text: str,
    rules: LanguageRules,
    rng: random.Random,
    *,
    zero_expansion: bool,
    prob: float,
) -> tuple[str, int, list[dict[str, str]]]:
    count = 0
    examples: list[dict[str, str]] = []
    recent: deque[str] = deque(maxlen=10)
    working = text

    for rule in rules.ai_slop_patterns:
        pattern = re.compile(rule["pattern"], re.IGNORECASE)
        candidates = rule.get("zero_expansion") if zero_expansion else rule.get("replacements")
        if not candidates:
            candidates = rule.get("replacements", [])
        if not candidates:
            continue

        def _replace(match: re.Match[str]) -> str:
            nonlocal count
            orig = match.group(0)
            # Los patrones AI-slop se limpian con prioridad alta cuando intensidad >= 25
            if prob < 0.2 and rng.random() > (prob * 3.0):
                return orig

            if zero_expansion:
                orig_wc = len(orig.split())
                exact = [c for c in candidates if len(c.split()) == orig_wc]
                pool = exact if exact else candidates
                if not exact and all(len(c.split()) > orig_wc for c in candidates):
                    return orig
            else:
                pool = candidates

            fresh = [c for c in pool if c.lower() not in recent]
            choice = rng.choice(fresh or pool)
            recent.append(choice.lower())

            # Preservar espacio final si el match incluia espacio tras coma
            adapted = _match_case(orig.lstrip(), choice)
            if orig.endswith(" ") and not adapted.endswith(" "):
                adapted += " "
            elif not orig.endswith(" ") and adapted.endswith(" "):
                adapted = adapted.rstrip()

            count += 1
            examples.append(
                {
                    "before": orig.strip(),
                    "after": adapted.strip(),
                    "category": str(rule.get("category", "ai_slop")),
                }
            )
            return adapted

        working = pattern.sub(_replace, working)

    return working, count, examples


def _apply_synonym_variation(
    text: str,
    rules: LanguageRules,
    rng: random.Random,
    *,
    zero_expansion: bool,
    prob: float,
) -> tuple[str, int]:
    if prob <= 0.0:
        return text, 0

    count = 0
    recent: deque[str] = deque(maxlen=16)

    paragraphs = text.split("\n")
    out_paragraphs: list[str] = []

    for para in paragraphs:
        if not para.strip():
            out_paragraphs.append(para)
            continue

        sentences = _SENTENCE_SPLIT_RE.split(para)
        new_sentences: list[str] = []

        for sent in sentences:
            words_in_sent = {w.lower() for w in _WORD_TOKEN_RE.findall(sent)}

            def _swap(match: re.Match[str]) -> str:
                nonlocal count
                word = match.group(0)
                if word.startswith("PLMASK"):
                    return word
                key = word.lower()
                if key not in rules.synonyms:
                    return word
                if rng.random() > prob * 0.72:
                    return word

                options = list(rules.synonyms[key])
                if zero_expansion:
                    options = [o for o in options if len(o.split()) == 1]
                # Evitar colision con palabras ya presentes en la oracion o usadas recientemente
                filtered = [o for o in options if o.lower() not in words_in_sent and o.lower() not in recent]
                if not filtered:
                    filtered = [o for o in options if o.lower() not in words_in_sent]
                if not filtered:
                    return word

                picked = rng.choice(filtered)
                recent.append(picked.lower())
                words_in_sent.add(picked.lower())
                count += 1
                return _match_case(word, picked)

            new_sentences.append(_WORD_TOKEN_RE.sub(_swap, sent))

        out_paragraphs.append(" ".join(new_sentences))

    return "\n".join(out_paragraphs), count


def _apply_burstiness_variation(
    text: str,
    language: str,
    rng: random.Random,
    *,
    prob: float,
) -> tuple[str, int]:
    """Rompe la cadencia uniforme de oraciones largas dividiendolas en nexos seguros."""
    if prob < 0.25:
        return text, 0

    if language == "es":
        split_pattern = re.compile(
            r",\s+(?:mientras que|ya que|dado que|por lo cual|lo cual|aunque|pero también)\s+",
            re.IGNORECASE,
        )
        starters = ["Mientras tanto, ", "Además, ", "En paralelo, ", "Con todo, "]
    else:
        split_pattern = re.compile(
            r",\s+(?:whereas|while also|which also|and therefore|although|yet also)\s+",
            re.IGNORECASE,
        )
        starters = ["Meanwhile, ", "In turn, ", "At the same time, ", "Still, "]

    edits = 0
    paragraphs = text.split("\n")
    out_paragraphs: list[str] = []

    for para in paragraphs:
        if not para.strip() or "@@PLMASK" in para:
            out_paragraphs.append(para)
            continue

        sentences = _SENTENCE_SPLIT_RE.split(para)
        adjusted: list[str] = []

        for sent in sentences:
            wc = len(sent.split())
            if wc >= 24 and rng.random() < prob * 0.65:
                match = split_pattern.search(sent)
                if match and match.start() > 35 and (len(sent) - match.end()) > 25:
                    left = sent[: match.start()].rstrip(" ,;") + "."
                    right_raw = sent[match.end() :].lstrip()
                    if right_raw:
                        # Alternar entre inicio directo o conector breve para variar ritmo
                        if rng.random() < 0.65:
                            right = right_raw[0].upper() + right_raw[1:]
                        else:
                            right = rng.choice(starters) + right_raw[0].lower() + right_raw[1:]
                        adjusted.append(f"{left} {right}")
                        edits += 1
                        continue
            adjusted.append(sent)

        out_paragraphs.append(" ".join(adjusted))

    return "\n".join(out_paragraphs), edits


def transform_text_deterministic(text: str, options: EngineOptions) -> TextTransformResult:
    """Ejecuta el pipeline deterministico completo sobre un bloque de texto."""
    lang = detect_language(text, options.language)
    rules = load_language_rules(lang)
    rng = random.Random(options.seed if options.seed is not None else 2026)
    prob = _intensity_probability(options.intensity)

    mask_ctx = mask_protected_spans(
        text,
        is_latex=options.is_latex,
        protected_terms=options.protected_terms,
    )
    working = mask_ctx.masked_text

    slop_count = 0
    slop_examples: list[dict[str, str]] = []
    if options.clean_ai_slop and options.intensity > 0:
        working, slop_count, slop_examples = _apply_ai_slop_rules(
            working,
            rules,
            rng,
            zero_expansion=options.zero_expansion,
            prob=prob,
        )

    syn_count = 0
    if options.vary_synonyms and options.intensity > 0:
        working, syn_count = _apply_synonym_variation(
            working,
            rules,
            rng,
            zero_expansion=options.zero_expansion,
            prob=prob,
        )

    burst_edits = 0
    if options.vary_burstiness and not options.zero_expansion and options.intensity >= 30:
        working, burst_edits = _apply_burstiness_variation(
            working,
            lang,
            rng,
            prob=prob,
        )

    # Limpieza de espacios dobles accidentales preservando saltos de linea
    working = re.sub(r"[ \t]{2,}", " ", working)
    restored = mask_ctx.unmask(working)

    return TextTransformResult(
        transformed_text=restored,
        detected_language=lang,
        slop_replacements=slop_count,
        synonym_replacements=syn_count,
        burstiness_edits=burst_edits,
        protected_spans_count=len(mask_ctx.tokens),
        matched_slop_examples=slop_examples,
    )


def transform_source_code_comments(
    code: str,
    extension: str,
    options: EngineOptions,
) -> tuple[str, int]:
    """Limpia y reestructura SOLO comentarios naturales sin tocar strings ni codigo ejecutable."""
    ext = extension.lower().lstrip(".")
    hash_langs = {"py", "sh", "bash", "rb", "yaml", "yml", "toml", "r"}
    slash_langs = {"js", "ts", "jsx", "tsx", "java", "c", "cpp", "h", "hpp", "cs", "go", "rs", "php", "swift", "kt"}
    sql_langs = {"sql"}
    html_langs = {"html", "htm", "xml"}

    comments_touched = 0
    out: list[str] = []
    i = 0
    n = len(code)
    in_quote: str | None = None
    triple_quote: str | None = None

    def _clean_comment_body(body: str) -> str:
        nonlocal comments_touched
        stripped = body.strip()
        # No tocar directivas tecnicas (#!, noqa, type:, pylint, eslint, pragma, TODO)
        if not stripped or re.match(r"^(?:!|noqa|type:|pylint:|eslint|@ts-|pragma|coding[:=]|#region|#endregion)", stripped, re.IGNORECASE):
            return body
        if len(stripped.split()) < 3:
            return body
        res = transform_text_deterministic(stripped, options)
        if res.transformed_text != stripped:
            comments_touched += 1
            leading = body[: len(body) - len(body.lstrip())]
            trailing = body[len(body.rstrip()) :]
            return f"{leading}{res.transformed_text}{trailing}"
        return body

    while i < n:
        ch = code[i]

        # Manejo de comillas triples en Python
        if ext == "py" and not in_quote:
            if triple_quote:
                if code[i : i + 3] == triple_quote:
                    out.append(triple_quote)
                    i += 3
                    triple_quote = None
                    continue
                if ch == "\\" and i + 1 < n:
                    out.append(code[i : i + 2])
                    i += 2
                    continue
                out.append(ch)
                i += 1
                continue
            if code[i : i + 3] in ('"""', "'''"):
                triple_quote = code[i : i + 3]
                out.append(triple_quote)
                i += 3
                continue

        # Manejo de literales de cadena normales
        if in_quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(code[i + 1])
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue

        if ch in ('"', "'", "`") and ext not in html_langs:
            in_quote = ch
            out.append(ch)
            i += 1
            continue

        # Comentarios de linea con #
        if ext in hash_langs and ch == "#":
            end = code.find("\n", i)
            if end == -1:
                end = n
            comment_body = code[i + 1 : end]
            out.append("#" + _clean_comment_body(comment_body))
            i = end
            continue

        # Comentarios de linea // y bloque /* ... */
        if ext in slash_langs:
            if code[i : i + 2] == "//":
                end = code.find("\n", i)
                if end == -1:
                    end = n
                comment_body = code[i + 2 : end]
                out.append("//" + _clean_comment_body(comment_body))
                i = end
                continue
            if code[i : i + 2] == "/*":
                end = code.find("*/", i + 2)
                if end == -1:
                    out.append(code[i:])
                    break
                comment_body = code[i + 2 : end]
                out.append("/*" + _clean_comment_body(comment_body) + "*/")
                i = end + 2
                continue

        # Comentarios SQL --
        if ext in sql_langs and code[i : i + 2] == "--":
            end = code.find("\n", i)
            if end == -1:
                end = n
            comment_body = code[i + 2 : end]
            out.append("--" + _clean_comment_body(comment_body))
            i = end
            continue

        # Comentarios HTML <!-- ... -->
        if ext in html_langs and code[i : i + 4] == "<!--":
            end = code.find("-->", i + 4)
            if end == -1:
                out.append(code[i:])
                break
            comment_body = code[i + 4 : end]
            out.append("<!--" + _clean_comment_body(comment_body) + "-->")
            i = end + 3
            continue

        out.append(ch)
        i += 1

    return "".join(out), comments_touched
