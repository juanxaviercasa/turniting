"""Capa 1 — Limpieza forense de Unicode invisible, marcas de agua, Bidi y homoglífos.

Inspirado en las mejores practicas de `obrenoalvim/no-watermark`, `RoustyTousty/NoMark`
y `hiberius-unicode-toolkit`:
- Purga caracteres de ancho cero (ZWSP, ZWNJ, Word Joiner, BOM, Soft Hyphen).
- Preserva secuencias legitimas de emojis unidos por ZWJ (U+200D) y Variation Selectors
  validos (FE0F) adjuntos a emojis.
- Elimina esteganografia Unicode Tag Block (U+E0000..U+E007F) y controles Bidi (Trojan Source).
- Normaliza espacios anomalos Unicode a ASCII 0x20.
- Normaliza homoglífos cirilicos/griegos SOLO cuando aparecen infiltrados dentro de palabras latinas.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

# Caracteres invisibles / ancho cero eliminables de forma incondicional
ALWAYS_STRIP_INVISIBLE: dict[int, tuple[str, str]] = {
    0x200B: ("zero_width", "ZERO WIDTH SPACE"),
    0x200C: ("zero_width", "ZERO WIDTH NON-JOINER"),
    0x2060: ("zero_width", "WORD JOINER"),
    0x2061: ("zero_width", "FUNCTION APPLICATION"),
    0x2062: ("zero_width", "INVISIBLE TIMES"),
    0x2063: ("zero_width", "INVISIBLE SEPARATOR"),
    0x2064: ("zero_width", "INVISIBLE PLUS"),
    0xFEFF: ("zero_width", "ZERO WIDTH NO-BREAK SPACE (BOM)"),
    0x00AD: ("zero_width", "SOFT HYPHEN"),
    0x034F: ("zero_width", "COMBINING GRAPHEME JOINER"),
    0x061C: ("zero_width", "ARABIC LETTER MARK"),
    0x180E: ("zero_width", "MONGOLIAN VOWEL SEPARATOR"),
    0x115F: ("zero_width", "HANGUL CHOSEONG FILLER"),
    0x1160: ("zero_width", "HANGUL JUNGSEONG FILLER"),
    0x3164: ("zero_width", "HANGUL FILLER"),
    0xFFA0: ("zero_width", "HALFWIDTH HANGUL FILLER"),
}

# Controles bidireccionales (vectores Trojan Source y marcas ocultas)
BIDI_CONTROLS: dict[int, str] = {
    0x200E: "LEFT-TO-RIGHT MARK",
    0x200F: "RIGHT-TO-LEFT MARK",
    0x202A: "LEFT-TO-RIGHT EMBEDDING",
    0x202B: "RIGHT-TO-LEFT EMBEDDING",
    0x202C: "POP DIRECTIONAL FORMATTING",
    0x202D: "LEFT-TO-RIGHT OVERRIDE",
    0x202E: "RIGHT-TO-LEFT OVERRIDE",
    0x2066: "LEFT-TO-RIGHT ISOLATE",
    0x2067: "RIGHT-TO-LEFT ISOLATE",
    0x2068: "FIRST STRONG ISOLATE",
    0x2069: "POP DIRECTIONAL ISOLATE",
}

# Espacios Unicode anomalos -> espacio ASCII normal
ANOMALOUS_SPACES: dict[int, str] = {
    0x00A0: "NO-BREAK SPACE",
    0x1680: "OGHAM SPACE MARK",
    0x2000: "EN QUAD",
    0x2001: "EM QUAD",
    0x2002: "EN SPACE",
    0x2003: "EM SPACE",
    0x2004: "THREE-PER-EM SPACE",
    0x2005: "FOUR-PER-EM SPACE",
    0x2006: "SIX-PER-EM SPACE",
    0x2007: "FIGURE SPACE",
    0x2008: "PUNCTUATION SPACE",
    0x2009: "THIN SPACE",
    0x200A: "HAIR SPACE",
    0x202F: "NARROW NO-BREAK SPACE",
    0x205F: "MEDIUM MATHEMATICAL SPACE",
    0x3000: "IDEOGRAPHIC SPACE",
}

# Homoglifos cirilicos/griegos usados para evadir/marcar palabras latinas
HOMOGLYPH_MAP: dict[str, str] = {
    # Cirilico -> Latino
    "\u0430": "a", "\u0410": "A",
    "\u0435": "e", "\u0415": "E",
    "\u043E": "o", "\u041E": "O",
    "\u0440": "p", "\u0420": "P",
    "\u0441": "c", "\u0421": "C",
    "\u0443": "y", "\u0423": "Y",
    "\u0445": "x", "\u0425": "X",
    "\u0456": "i", "\u0406": "I",
    "\u0458": "j", "\u0408": "J",
    "\u0455": "s", "\u0405": "S",
    "\u0412": "B", "\u041D": "H",
    "\u041A": "K", "\u041C": "M",
    "\u0422": "T",
    # Griego -> Latino
    "\u03B1": "a", "\u0391": "A",
    "\u0392": "B", "\u0395": "E",
    "\u0396": "Z", "\u0397": "H",
    "\u0399": "I", "\u039A": "K",
    "\u039C": "M", "\u039D": "N",
    "\u03BF": "o", "\u039F": "O",
    "\u03A1": "P", "\u03A4": "T",
    "\u03A5": "Y", "\u03A7": "X",
}

# Comillas y guiones tipograficos frecuentes en salida de LLMs
SMART_TYPOGRAPHY: dict[str, str] = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201A": ",",
    "\u201C": '"',
    "\u201D": '"',
    "\u201E": '"',
    "\u2026": "...",
    "\u2212": "-",
}

_LATIN_CHAR_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]")
_TOKEN_RE = re.compile(r"\S+")


def _is_emoji_like(ch: str) -> bool:
    """Heuristica rapida para detectar si un caracter pertenece a bloques emoji/simbolos."""
    cp = ord(ch)
    return (
        0x1F300 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x1F1E6 <= cp <= 0x1F1FF
        or cp in {0x231A, 0x231B, 0x23E9, 0x23F0, 0x23F3, 0x25FD, 0x25FE, 0x2B50, 0x2B55, 0x2764}
    )


def _is_tag_block(cp: int) -> bool:
    return 0xE0000 <= cp <= 0xE007F


def _is_variation_selector(cp: int) -> bool:
    return (0xFE00 <= cp <= 0xFE0F) or (0xE0100 <= cp <= 0xE01EF)


@dataclass
class UnicodeFinding:
    codepoint: str
    name: str
    category: str
    count: int = 0
    positions: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "codepoint": self.codepoint,
            "name": self.name,
            "category": self.category,
            "count": self.count,
            "sample_positions": self.positions[:8],
        }


@dataclass
class UnicodeReport:
    cleaned_text: str
    total_removed_or_normalized: int
    counts_by_category: dict[str, int]
    findings: list[UnicodeFinding]
    em_dashes_normalized: int = 0
    smart_quotes_normalized: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_removed_or_normalized": self.total_removed_or_normalized,
            "counts_by_category": self.counts_by_category,
            "em_dashes_normalized": self.em_dashes_normalized,
            "smart_quotes_normalized": self.smart_quotes_normalized,
            "findings": [f.to_dict() for f in self.findings],
        }


def _record(
    findings_map: dict[str, UnicodeFinding],
    counts_by_cat: dict[str, int],
    cp: int,
    name: str,
    category: str,
    pos: int,
) -> None:
    key = f"U+{cp:04X}"
    if key not in findings_map:
        findings_map[key] = UnicodeFinding(codepoint=key, name=name, category=category)
    findings_map[key].count += 1
    if len(findings_map[key].positions) < 12:
        findings_map[key].positions.append(pos)
    counts_by_cat[category] = counts_by_cat.get(category, 0) + 1


def _normalize_mixed_homoglyphs(
    text: str,
    findings_map: dict[str, UnicodeFinding],
    counts_by_cat: dict[str, int],
) -> str:
    """Reemplaza homoglifos solo en palabras que mezclan caracteres latinos y cirilicos/griegos."""

    def _fix_token(match: re.Match[str]) -> str:
        token = match.group(0)
        if not any(ch in HOMOGLYPH_MAP for ch in token):
            return token
        # Si el token tiene al menos una letra latina o el documento es predominantemente latino
        if not _LATIN_CHAR_RE.search(token):
            # Revisar si TODOS sus caracteres alfabeticos son homoglifos cortos aislados en un texto latino
            alpha_chars = [c for c in token if c.isalpha()]
            if not alpha_chars or not all(c in HOMOGLYPH_MAP for c in alpha_chars):
                return token
        start = match.start()
        out_chars: list[str] = []
        for idx, ch in enumerate(token):
            if ch in HOMOGLYPH_MAP:
                cp = ord(ch)
                name = unicodedata.name(ch, f"HOMOGLYPH {cp:04X}")
                _record(findings_map, counts_by_cat, cp, f"{name} -> '{HOMOGLYPH_MAP[ch]}'", "homoglyph", start + idx)
                out_chars.append(HOMOGLYPH_MAP[ch])
            else:
                out_chars.append(ch)
        return "".join(out_chars)

    # Solo activar limpieza de tokens totalmente homoglifos si el texto global es mayoritariamente latino
    latin_count = len(_LATIN_CHAR_RE.findall(text))
    total_alpha = sum(1 for c in text if c.isalpha())
    mostly_latin = total_alpha > 0 and (latin_count / total_alpha) >= 0.65

    if not mostly_latin:
        # Solo corregir tokens genuinamente mixtos (latino + homoglifo en la misma palabra)
        def _fix_mixed_only(match: re.Match[str]) -> str:
            token = match.group(0)
            if _LATIN_CHAR_RE.search(token) and any(ch in HOMOGLYPH_MAP for ch in token):
                return _fix_token(match)
            return token

        return _TOKEN_RE.sub(_fix_mixed_only, text)

    return _TOKEN_RE.sub(_fix_token, text)


def scrub_unicode(
    text: str,
    *,
    strip_invisible: bool = True,
    normalize_spaces: bool = True,
    normalize_homoglyphs: bool = True,
    normalize_typography: bool = True,
    smooth_em_dashes: bool = True,
) -> UnicodeReport:
    """Audita y limpia de forma deterministica huellas Unicode invisibles y tipografia de LLM."""
    findings_map: dict[str, UnicodeFinding] = {}
    counts_by_cat: dict[str, int] = {}
    out: list[str] = []
    n = len(text)

    for i, ch in enumerate(text):
        cp = ord(ch)

        if strip_invisible:
            # 1. Caracteres siempre invisibles / ancho cero
            if cp in ALWAYS_STRIP_INVISIBLE:
                cat, name = ALWAYS_STRIP_INVISIBLE[cp]
                _record(findings_map, counts_by_cat, cp, name, cat, i)
                continue

            # 2. Controles bidireccionales (Trojan Source)
            if cp in BIDI_CONTROLS:
                _record(findings_map, counts_by_cat, cp, BIDI_CONTROLS[cp], "bidi_control", i)
                continue

            # 3. Bloque Unicode Tags (esteganografia / ASCII smuggling)
            if _is_tag_block(cp):
                name = unicodedata.name(ch, f"UNICODE TAG U+{cp:04X}")
                _record(findings_map, counts_by_cat, cp, name, "unicode_tag_stego", i)
                continue

            # 4. ZWJ (U+200D): conservar SOLO si une emojis legitimos
            if cp == 0x200D:
                prev_ch = text[i - 1] if i > 0 else ""
                next_ch = text[i + 1] if i + 1 < n else ""
                if (prev_ch and (_is_emoji_like(prev_ch) or ord(prev_ch) == 0xFE0F)) and (
                    next_ch and _is_emoji_like(next_ch)
                ):
                    out.append(ch)
                else:
                    _record(findings_map, counts_by_cat, cp, "ZERO WIDTH JOINER (non-emoji)", "zero_width", i)
                continue

            # 5. Variation selectors sueltos (no adjuntos a emoji)
            if _is_variation_selector(cp):
                prev_ch = text[i - 1] if i > 0 else ""
                if cp == 0xFE0F and prev_ch and _is_emoji_like(prev_ch):
                    out.append(ch)
                else:
                    name = unicodedata.name(ch, f"VARIATION SELECTOR U+{cp:04X}")
                    _record(findings_map, counts_by_cat, cp, name, "variation_selector", i)
                continue

            # 6. Line/Paragraph separators anomalos
            if cp in {0x2028, 0x2029}:
                name = "LINE SEPARATOR" if cp == 0x2028 else "PARAGRAPH SEPARATOR"
                _record(findings_map, counts_by_cat, cp, name, "anomalous_separator", i)
                out.append("\n")
                continue

        if normalize_spaces and cp in ANOMALOUS_SPACES:
            _record(findings_map, counts_by_cat, cp, ANOMALOUS_SPACES[cp], "anomalous_space", i)
            out.append(" ")
            continue

        out.append(ch)

    cleaned = "".join(out)

    # 7. Homoglifos infiltrados
    if normalize_homoglyphs:
        cleaned = _normalize_mixed_homoglyphs(cleaned, findings_map, counts_by_cat)

    # 8. Tipografia de LLM (comillas curvas y elipsis)
    smart_quotes_normalized = 0
    if normalize_typography:
        for src, dst in SMART_TYPOGRAPHY.items():
            cnt = cleaned.count(src)
            if cnt:
                smart_quotes_normalized += cnt
                cp = ord(src)
                _record(findings_map, counts_by_cat, cp, unicodedata.name(src, src), "llm_typography", 0)
                findings_map[f"U+{cp:04X}"].count = cnt
                counts_by_cat["llm_typography"] = counts_by_cat.get("llm_typography", 0) + (cnt - 1)
                cleaned = cleaned.replace(src, dst)

    # 9. Suavizado de guiones largos (em-dash '—' / en-dash '–') muy delatores en LLMs
    em_dashes_normalized = 0
    if smooth_em_dashes:
        em_cnt = cleaned.count("\u2014")
        if em_cnt:
            em_dashes_normalized += em_cnt
            # Patron pareado: " — inciso — " -> " (inciso) " o ", inciso, "
            cleaned = re.sub(r"\s*\u2014\s*([^\u2014\n]{3,90}?)\s*\u2014\s*", r", \1, ", cleaned)
            # Guion largo simple entre clausulas -> "; " o ", "
            cleaned = re.sub(r"\s*\u2014\s*", ", ", cleaned)
            # Limpiar puntuacion duplicada generada (ej. ", ," o "., ")
            cleaned = re.sub(r",\s*,", ",", cleaned)
            cleaned = re.sub(r"\.\s*,", ".", cleaned)
            _record(findings_map, counts_by_cat, 0x2014, "EM DASH -> natural punctuation", "llm_typography", 0)
            findings_map["U+2014"].count = em_cnt
            counts_by_cat["llm_typography"] = counts_by_cat.get("llm_typography", 0) + (em_cnt - 1)

        en_cnt = cleaned.count("\u2013")
        if en_cnt:
            # Conservar rangos numericos como 2020-2026 con guion normal
            em_dashes_normalized += en_cnt
            cleaned = re.sub(r"(?<=\d)\u2013(?=\d)", "-", cleaned)
            cleaned = re.sub(r"\s*\u2013\s*", " - ", cleaned)
            _record(findings_map, counts_by_cat, 0x2013, "EN DASH -> hyphen", "llm_typography", 0)
            findings_map["U+2013"].count = en_cnt
            counts_by_cat["llm_typography"] = counts_by_cat.get("llm_typography", 0) + (en_cnt - 1)

    total = sum(f.count for f in findings_map.values())
    findings = sorted(findings_map.values(), key=lambda f: f.count, reverse=True)

    return UnicodeReport(
        cleaned_text=cleaned,
        total_removed_or_normalized=total,
        counts_by_category=counts_by_cat,
        findings=findings,
        em_dashes_normalized=em_dashes_normalized,
        smart_quotes_normalized=smart_quotes_normalized,
    )


def audit_unicode_only(text: str) -> UnicodeReport:
    """Audita huellas Unicode sin alterar el texto original del llamador (retorna solo reporte)."""
    return scrub_unicode(
        text,
        strip_invisible=True,
        normalize_spaces=True,
        normalize_homoglyphs=True,
        normalize_typography=True,
        smooth_em_dashes=True,
    )
