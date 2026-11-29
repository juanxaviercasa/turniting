"""Enmascaramiento estricto (Placeholder Masking) para proteger zonas criticas.

Garantiza que ecuaciones LaTeX, citas academicas, bloques de codigo, URLs, correos
y terminos protegidos definidos por el usuario nunca sean alterados por las reglas
linguisticas ni por el conector opcional a Ollama local.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class MaskContext:
    masked_text: str
    tokens: dict[str, str] = field(default_factory=dict)

    def unmask(self, text: str) -> str:
        restored = text
        # Restaurar en orden inverso para soportar mascaras anidadas
        for token in reversed(list(self.tokens.keys())):
            restored = restored.replace(token, self.tokens[token])
        return restored


_PROTECTED_PATTERNS_COMMON: list[re.Pattern[str]] = [
    # Bloques de codigo Markdown ```...```
    re.compile(r"```[\s\S]*?```"),
    # Codigo en linea `...`
    re.compile(r"`[^`\n]+`"),
    # URLs y correos
    re.compile(r"https?://[^\s<>()\"']+"),
    re.compile(r"\b[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
    # Citas academicas [1], [1, 2], (Autor, 2024)
    re.compile(r"\[(?:\d+(?:\s*[-,]\s*\d+)*)\]"),
    re.compile(r"\([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\-]+(?:\s+(?:et\s+al\.|&|y)\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\-]+)?,\s*\d{4}[a-z]?\)"),
]

_PROTECTED_PATTERNS_LATEX: list[re.Pattern[str]] = [
    # Entornos matematicos / codigo LaTeX
    re.compile(
        r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?|verbatim|lstlisting|minted|tikzpicture|tabular|table|figure)\}[\s\S]*?\\end\{\1\}"
    ),
    # Bloques matematicos $$...$$ y \[...\]
    re.compile(r"\$\$[\s\S]*?\$\$"),
    re.compile(r"\\\[[\s\S]*?\\\]"),
    # Matematicas en linea \(...\) y $...$
    re.compile(r"\\\([\s\S]*?\\\)"),
    re.compile(r"(?<!\\)\$(?!\$)([^$\n]+?)(?<!\\)\$"),
    # Comandos LaTeX criticos (\cite, \ref, \label, \usepackage, \newcommand, etc.)
    re.compile(r"\\(?:cite[a-z]*|ref|eqref|label|usepackage|documentclass|newcommand|renewcommand|includegraphics|bibliography|bibliographystyle|input|include)(?:\[[^\]]*\])?\{[^}]*\}"),
    # Comandos simples con llaves cortas o sin argumentos que no deben tocarse
    re.compile(r"\\[a-zA-Z]+\*?"),
]


def mask_protected_spans(
    text: str,
    *,
    is_latex: bool = False,
    protected_terms: list[str] | None = None,
) -> MaskContext:
    """Reemplaza temporalmente zonas protegidas por marcadores inertes `@@PL_MASK_N@@`."""
    tokens: dict[str, str] = {}
    counter = 0

    def _stash(match: re.Match[str]) -> str:
        nonlocal counter
        key = f"@@PLMASK{counter}@@"
        counter += 1
        tokens[key] = match.group(0)
        return key

    working = text

    if is_latex:
        for pat in _PROTECTED_PATTERNS_LATEX:
            working = pat.sub(_stash, working)

    for pat in _PROTECTED_PATTERNS_COMMON:
        working = pat.sub(_stash, working)

    if protected_terms:
        # Ordenar de mayor a menor longitud para evitar colisiones parciales
        cleaned_terms = sorted({t.strip() for t in protected_terms if t and t.strip()}, key=len, reverse=True)
        for term in cleaned_terms:
            term_pat = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE)
            working = term_pat.sub(_stash, working)

    return MaskContext(masked_text=working, tokens=tokens)
