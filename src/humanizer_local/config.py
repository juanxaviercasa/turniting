"""Configuracion centralizada desde variables de entorno (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = PROJECT_ROOT / "rules"
STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"

load_dotenv(PROJECT_ROOT / ".env", override=False)


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "si"}


def _as_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def is_loopback_url(url: str) -> bool:
    """Verifica que una URL apunte exclusivamente a la maquina local."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return parsed.scheme in {"http", "https"} and host in {"127.0.0.1", "localhost", "::1"}
    except Exception:
        return False


@dataclass(frozen=True)
class Settings:
    app_name: str = field(default_factory=lambda: os.getenv("APP_NAME", "PurgaLocal Studio"))
    app_host: str = field(default_factory=lambda: os.getenv("APP_HOST", "127.0.0.1"))
    app_port: int = field(default_factory=lambda: _as_int(os.getenv("PORT") or os.getenv("APP_PORT"), 8000))
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "local"))
    app_access_key: str = field(default_factory=lambda: os.getenv("APP_ACCESS_KEY", "").strip())
    default_language: str = field(default_factory=lambda: os.getenv("DEFAULT_LANGUAGE", "auto"))
    max_upload_mb: int = field(default_factory=lambda: _as_int(os.getenv("MAX_UPLOAD_MB"), 150))
    ollama_enabled: bool = field(default_factory=lambda: _as_bool(os.getenv("OLLAMA_ENABLED"), False))
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    ollama_model: str = field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "llama3.2"))
    ollama_timeout_seconds: int = field(default_factory=lambda: _as_int(os.getenv("OLLAMA_TIMEOUT_SECONDS"), 45))
    allow_remote_ollama: bool = field(default_factory=lambda: _as_bool(os.getenv("ALLOW_REMOTE_OLLAMA"), False))
    aidetect_enabled: bool = field(default_factory=lambda: _as_bool(os.getenv("AIDETECT_ENABLED"), True))
    aidetect_base_url: str = field(default_factory=lambda: os.getenv("AIDETECT_BASE_URL", "http://127.0.0.1:8765"))
    aidetect_default_model: str = field(default_factory=lambda: os.getenv("AIDETECT_DEFAULT_MODEL", "gpttrace-150m"))
    aidetect_timeout_seconds: int = field(default_factory=lambda: _as_int(os.getenv("AIDETECT_TIMEOUT_SECONDS"), 300))
    aidetect_max_chars: int = field(default_factory=lambda: _as_int(os.getenv("AIDETECT_MAX_CHARS"), 30000))
    mcp_allow_http_local_files: bool = field(default_factory=lambda: _as_bool(os.getenv("MCP_ALLOW_HTTP_LOCAL_FILES"), False))
    zero_retention_mode: bool = field(default_factory=lambda: _as_bool(os.getenv("ZERO_RETENTION_MODE"), True))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip()
            for o in os.getenv("CORS_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000").split(",")
            if o.strip()
        )
    )

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def validate_ollama_url(self, url: str | None = None) -> str:
        target = (url or self.ollama_base_url).strip().rstrip("/")
        if not self.allow_remote_ollama and not is_loopback_url(target):
            raise ValueError(
                "Por politica de privacidad 100% local, Ollama solo puede conectarse a localhost/127.0.0.1. "
                "Define ALLOW_REMOTE_OLLAMA=true en .env solo si operas tu propio servidor privado."
            )
        return target

    def validate_aidetect_url(self, url: str | None = None) -> str:
        target = (url or self.aidetect_base_url).strip().rstrip("/")
        if not is_loopback_url(target):
            raise ValueError(
                "Por politica de privacidad 100% local, ai-detect solo puede conectarse a 127.0.0.1 / localhost."
            )
        return target


settings = Settings()
