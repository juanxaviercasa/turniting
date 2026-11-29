"""Cargador desacoplado de reglas JSON (es / en) y detector automatico de idioma."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from humanizer_local.config import RULES_DIR

_ES_MARKERS = {
    "el", "la", "los", "las", "de", "del", "que", "en", "por", "para", "con",
    "una", "uno", "como", "pero", "más", "mas", "sin", "embargo", "además",
    "ademas", "también", "tambien", "sobre", "entre", "esta", "este", "estos",
    "estas", "son", "fue", "han", "según", "segun", "donde", "cuando",
}

_EN_MARKERS = {
    "the", "and", "that", "this", "with", "for", "from", "have", "has", "are",
    "were", "was", "not", "but", "into", "however", "furthermore", "moreover",
    "which", "their", "there", "these", "those", "while", "where", "between",
    "through", "should", "would", "could", "about", "because",
}

_WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")


@dataclass(frozen=True)
class LanguageRules:
    language: str
    ai_slop_patterns: tuple[dict[str, Any], ...]
    synonyms: dict[str, tuple[str, ...]]
    transitions: dict[str, tuple[str, ...]]
    corpus_seed: str


def detect_language(text: str, preferred: str = "auto") -> str:
    """Detecta si el texto esta en espanol ('es') o ingles ('en') de forma 100% local."""
    pref = (preferred or "auto").strip().lower()
    if pref in {"es", "en"}:
        return pref

    words = [w.lower() for w in _WORD_RE.findall(text)]
    if not words:
        return "es"

    es_hits = sum(1 for w in words if w in _ES_MARKERS)
    en_hits = sum(1 for w in words if w in _EN_MARKERS)
    # Bonificacion por tildes y eñes propias del espanol
    es_accents = sum(1 for ch in text if ch in "áéíóúüñÁÉÍÓÚÜÑ¿¡")
    es_score = es_hits + es_accents * 1.5

    return "es" if es_score >= en_hits else "en"


@lru_cache(maxsize=4)
def load_language_rules(language: str) -> LanguageRules:
    lang = "es" if language not in {"es", "en"} else language
    lang_dir = RULES_DIR / lang

    slop_data = json.loads((lang_dir / "ai_slop.json").read_text(encoding="utf-8"))
    syn_data = json.loads((lang_dir / "synonyms.json").read_text(encoding="utf-8"))
    trans_data = json.loads((lang_dir / "transitions.json").read_text(encoding="utf-8"))
    seed_text = (lang_dir / "corpus_seed.txt").read_text(encoding="utf-8").strip()

    synonyms_clean = {
        k.lower(): tuple(v)
        for k, v in syn_data.get("synonyms", {}).items()
        if isinstance(v, list) and v
    }
    transitions_clean = {
        k: tuple(v)
        for k, v in trans_data.get("groups", {}).items()
        if isinstance(v, list) and v
    }

    return LanguageRules(
        language=lang,
        ai_slop_patterns=tuple(slop_data.get("patterns", [])),
        synonyms=synonyms_clean,
        transitions=transitions_clean,
        corpus_seed=seed_text,
    )


def get_rules_inventory() -> dict[str, Any]:
    """Devuelve resumen de reglas cargadas para el inspector local."""
    inventory: dict[str, Any] = {}
    for lang in ("es", "en"):
        rules = load_language_rules(lang)
        inventory[lang] = {
            "ai_slop_rules": len(rules.ai_slop_patterns),
            "synonym_entries": len(rules.synonyms),
            "transition_groups": len(rules.transitions),
            "corpus_seed_bytes": len(rules.corpus_seed.encode("utf-8")),
        }
    return inventory
