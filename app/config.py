"""Configuración de la aplicación desde variables de entorno (.env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: str = "ollama"
    llm_model: str = "qwen3.5:9b"

    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_native_url: str = "http://127.0.0.1:11434"
    embedding_model: str = "nomic-embed-text:latest"

    whisper_model: str = "small"
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    whisper_language: str = "es"
    whisper_max_upload_mb: int = 25

    gemini_api_key: str = ""
    openai_api_key: str = ""
    openrouter_api_key: str = ""
    custom_base_url: str = ""
    custom_api_key: str = ""

    database_path: str = "data/polizas.db"

    def resolved_db_path(self) -> Path:
        p = Path(self.database_path)
        return p if p.is_absolute() else PROJECT_ROOT / p


@lru_cache
def get_settings() -> Settings:
    return Settings()
