"""Capa 4B — Conector opcional 100% local a Ollama (loopback unicamente por defecto).

Permite reescritura profunda offline guiada por las reglas de Wikipedia: Signs of AI writing,
manteniendo intactas ecuaciones, citas, codigo y terminos protegidos mediante mascaras.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from humanizer_local.config import settings
from humanizer_local.core.masker import mask_protected_spans


@dataclass
class OllamaStatus:
    available: bool
    base_url: str
    models: list[str]
    default_model: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "base_url": self.base_url,
            "models": self.models,
            "default_model": self.default_model,
            "error": self.error,
        }


def check_ollama_status(base_url: str | None = None) -> OllamaStatus:
    """Consulta de forma segura si existe un servidor Ollama activo en localhost."""
    try:
        validated_url = settings.validate_ollama_url(base_url)
    except ValueError as exc:
        return OllamaStatus(
            available=False,
            base_url=base_url or settings.ollama_base_url,
            models=[],
            default_model=settings.ollama_model,
            error=str(exc),
        )

    try:
        fast_timeout = httpx.Timeout(connect=0.25, read=1.2, write=0.5, pool=0.5)
        with httpx.Client(timeout=fast_timeout) as client:
            resp = client.get(f"{validated_url}/api/tags")
            resp.raise_for_status()
            payload = resp.json()
            models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
            return OllamaStatus(
                available=True,
                base_url=validated_url,
                models=models,
                default_model=models[0] if models and settings.ollama_model not in models else settings.ollama_model,
            )
    except Exception:
        return OllamaStatus(
            available=False,
            base_url=validated_url,
            models=[],
            default_model=settings.ollama_model,
            error="Ollama no esta activo en 127.0.0.1:11434 (el motor deterministico funciona sin el).",
        )


def rewrite_with_local_ollama(
    text: str,
    *,
    language: str,
    model: str | None = None,
    protected_terms: list[str] | None = None,
    is_latex: bool = False,
    zero_expansion: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Reescribe texto usando un modelo local en Ollama preservando marcadores protegidos."""
    validated_url = settings.validate_ollama_url()
    selected_model = (model or settings.ollama_model).strip()

    mask_ctx = mask_protected_spans(text, is_latex=is_latex, protected_terms=protected_terms)

    if language == "es":
        length_rule = "Manten aproximadamente el mismo numero de palabras sin alargar el texto." if zero_expansion else "Varia la longitud de las oraciones de forma natural (mezcla frases breves y medianas)."
        system_prompt = (
            "Eres un editor editorial humano experto en espanol. Reescribe el texto para eliminar "
            "cliches tipicos de IA (sin guiones largos '—', sin muletillas como 'cabe destacar', "
            "'desempena un papel fundamental', 'en el acelerado mundo actual', ni triadas mecanicas). "
            f"{length_rule} "
            "REGLA CRITICA: Conserva EXACTAMENTE los hechos, cifras y cualquier marcador @@PLMASK...@@ sin alterarlo. "
            "Devuelve UNICAMENTE el texto reescrito sin comentarios ni introducciones."
        )
    else:
        length_rule = "Keep roughly the exact same word count without expanding." if zero_expansion else "Vary sentence lengths naturally (mix short and medium sentences)."
        system_prompt = (
            "You are a human copy editor following Wikipedia's Signs of AI Writing guidelines. "
            "Rewrite the prose so it sounds crisp and human: remove em-dashes, puffery ('pivotal role', "
            "'delve into', 'tapestry', 'testament'), and repetitive triads. "
            f"{length_rule} "
            "CRITICAL RULE: Preserve all facts, numbers, and any @@PLMASK...@@ tokens verbatim. "
            "Output ONLY the revised text with no preamble."
        )

    with httpx.Client(timeout=float(settings.ollama_timeout_seconds)) as client:
        resp = client.post(
            f"{validated_url}/api/chat",
            json={
                "model": selected_model,
                "stream": False,
                "options": {"temperature": 0.65},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": mask_ctx.masked_text},
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()

    rewritten = (data.get("message", {}) or {}).get("content", "").strip()
    if not rewritten:
        return text, {"used": False, "model": selected_model, "note": "Respuesta vacia de Ollama; se mantuvo salida deterministica."}

    # Verificar que todos los marcadores protegidos sigan presentes; si falta alguno, restaurar de forma segura
    missing = [tok for tok in mask_ctx.tokens if tok not in rewritten]
    if missing:
        return text, {
            "used": False,
            "model": selected_model,
            "note": f"Ollama omitio {len(missing)} bloque(s) protegido(s); se aplico fallback deterministico seguro.",
        }

    restored = mask_ctx.unmask(rewritten)
    return restored, {
        "used": True,
        "model": selected_model,
        "base_url": validated_url,
        "protected_tokens_verified": len(mask_ctx.tokens),
    }
