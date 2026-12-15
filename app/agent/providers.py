"""Catálogo de proveedores LLM, descubrimiento de modelos Ollama y configuración en caliente."""

from __future__ import annotations

import ipaddress
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from dotenv import set_key

from app.config import PROJECT_ROOT, Settings
from app.models.schemas import LLMConfigUpdateIn, LLMProviderName

PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "ollama": {
        "label": "Ollama (Local / Red local)",
        "default_base_url": "http://127.0.0.1:11434/v1",
        "requires_api_key": False,
        "suggested_models": [
            "qwen3.5:9b",
            "gemma4:latest",
            "qwen3:14b",
            "qwen3.5:27b",
            "qwen4",
            "llama3.1:latest",
        ],
        "notes": "Ejecución local (24 GB Mac) o en servidor LAN (p. ej. PC con RTX 5070 Ti para qwen4).",
    },
    "gemini": {
        "label": "Google Gemini (Nube)",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "requires_api_key": True,
        "suggested_models": ["gemini-2.5-flash", "gemini-2.5-pro"],
        "notes": "Requiere GEMINI_API_KEY de Google AI Studio.",
    },
    "openai": {
        "label": "OpenAI (Nube)",
        "default_base_url": "https://api.openai.com/v1",
        "requires_api_key": True,
        "suggested_models": ["gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini"],
        "notes": "Requiere OPENAI_API_KEY.",
    },
    "openrouter": {
        "label": "OpenRouter (Multi-modelo Nube)",
        "default_base_url": "https://openrouter.ai/api/v1",
        "requires_api_key": True,
        "suggested_models": [
            "anthropic/claude-sonnet-4",
            "google/gemini-2.5-flash",
            "qwen/qwen3-235b-a22b",
        ],
        "notes": "Permite probar modelos Claude, Gemini, GPT o Qwen grandes con una sola API key.",
    },
    "custom": {
        "label": "Endpoint OpenAI-compatible personalizado",
        "default_base_url": "",
        "requires_api_key": False,
        "suggested_models": [],
        "notes": "Para LM Studio, vLLM, llama.cpp server o túnel remoto.",
    },
}


def is_local_or_lan_url(url: str) -> bool:
    """Detecta si la URL apunta a localhost o red privada (para omitir proxies HTTP)."""
    if not url:
        return True
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def discover_ollama_models(native_url: str) -> list[dict[str, str]]:
    """Lista los modelos instalados en Ollama vía API HTTP o fallback por CLI."""
    clean_url = native_url.rstrip("/")
    try:
        with httpx.Client(trust_env=False, timeout=3.5) as client:
            resp = client.get(f"{clean_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models: list[dict[str, str]] = []
            for item in data.get("models", []):
                size_bytes = item.get("size") or 0
                size_gb = f"{size_bytes / (1024**3):.1f} GB" if size_bytes else ""
                models.append(
                    {
                        "name": item["name"],
                        "size": size_gb,
                        "source": "ollama-http",
                    }
                )
            if models:
                return models
    except Exception:
        pass

    # Fallback a CLI solo si apunta a localhost
    if is_local_or_lan_url(clean_url) and ("127.0.0.1" in clean_url or "localhost" in clean_url):
        candidates = []
        which_ollama = shutil.which("ollama")
        if which_ollama:
            candidates.append(which_ollama)
        if Path("/usr/local/bin/ollama").exists() and "/usr/local/bin/ollama" not in candidates:
            candidates.append("/usr/local/bin/ollama")
        for binary in candidates:
            try:
                res = subprocess.run(
                    [binary, "list"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0 and res.stdout:
                    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
                    out = []
                    for ln in lines[1:]:
                        parts = ln.split()
                        if len(parts) >= 3:
                            size = f"{parts[2]} {parts[3]}" if len(parts) >= 4 else parts[2]
                            out.append({"name": parts[0], "size": size, "source": "ollama-cli"})
                    if out:
                        return out
            except Exception:
                continue
    return []


@dataclass
class RuntimeLLMConfig:
    """Estado mutable en caliente de proveedor y modelo activo."""

    provider: LLMProviderName
    model: str
    ollama_base_url: str
    ollama_native_url: str
    embedding_model: str = "nomic-embed-text:latest"
    custom_base_url: str = ""
    api_keys: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_settings(cls, settings: Settings) -> RuntimeLLMConfig:
        provider: LLMProviderName = (
            settings.llm_provider
            if settings.llm_provider in PROVIDER_CATALOG
            else "ollama"
        )  # type: ignore[assignment]
        return cls(
            provider=provider,
            model=settings.llm_model,
            ollama_base_url=settings.ollama_base_url,
            ollama_native_url=settings.ollama_native_url,
            embedding_model=settings.embedding_model,
            custom_base_url=settings.custom_base_url,
            api_keys={
                "gemini": settings.gemini_api_key,
                "openai": settings.openai_api_key,
                "openrouter": settings.openrouter_api_key,
                "custom": settings.custom_api_key,
            },
        )

    def resolved_connection(self) -> tuple[str, str]:
        """Devuelve (base_url, api_key) para el proveedor activo."""
        if self.provider == "ollama":
            return self.ollama_base_url, "ollama"
        if self.provider == "custom":
            if not self.custom_base_url:
                raise ValueError("Debes configurar CUSTOM_BASE_URL para usar el proveedor custom.")
            return self.custom_base_url, self.api_keys.get("custom") or "custom-no-key"

        catalog = PROVIDER_CATALOG[self.provider]
        key = self.api_keys.get(self.provider, "").strip()
        if catalog["requires_api_key"] and not key:
            raise ValueError(
                f"Falta la API key para '{self.provider}'. Configúrala en .env o en el selector de modelo."
            )
        return catalog["default_base_url"], key

    def update(self, payload: LLMConfigUpdateIn, env_path: Path | None = None) -> None:
        """Actualiza la configuración activa y opcionalmente la persiste en .env."""
        self.provider = payload.provider
        self.model = payload.model.strip()

        if payload.ollama_base_url is not None and payload.ollama_base_url.strip():
            self.ollama_base_url = payload.ollama_base_url.strip()
        if payload.ollama_native_url is not None and payload.ollama_native_url.strip():
            self.ollama_native_url = payload.ollama_native_url.strip()
        elif payload.ollama_base_url and payload.ollama_base_url.strip():
            self.ollama_native_url = payload.ollama_base_url.strip().removesuffix("/v1").rstrip("/")

        if payload.custom_base_url is not None:
            self.custom_base_url = payload.custom_base_url.strip()

        if payload.api_key is not None and payload.api_key.strip():
            if payload.provider in {"gemini", "openai", "openrouter", "custom"}:
                self.api_keys[payload.provider] = payload.api_key.strip()

        if payload.persist_to_env:
            target = env_path or (PROJECT_ROOT / ".env")
            if not target.exists():
                target.write_text("", encoding="utf-8")
            set_key(str(target), "LLM_PROVIDER", self.provider)
            set_key(str(target), "LLM_MODEL", self.model)
            set_key(str(target), "OLLAMA_BASE_URL", self.ollama_base_url)
            set_key(str(target), "OLLAMA_NATIVE_URL", self.ollama_native_url)
            if self.custom_base_url:
                set_key(str(target), "CUSTOM_BASE_URL", self.custom_base_url)
            if payload.api_key and payload.api_key.strip():
                env_map = {
                    "gemini": "GEMINI_API_KEY",
                    "openai": "OPENAI_API_KEY",
                    "openrouter": "OPENROUTER_API_KEY",
                    "custom": "CUSTOM_API_KEY",
                }
                if payload.provider in env_map:
                    set_key(str(target), env_map[payload.provider], payload.api_key.strip())

    def to_public_dict(self) -> dict[str, Any]:
        """Serializa la configuración actual sin exponer claves secretas."""
        ollama_installed = discover_ollama_models(self.ollama_native_url)
        providers_view = {}
        for key, meta in PROVIDER_CATALOG.items():
            has_key = (
                True
                if not meta["requires_api_key"]
                else bool(self.api_keys.get(key, "").strip())
            )
            models = (
                [m["name"] for m in ollama_installed]
                if key == "ollama" and ollama_installed
                else meta["suggested_models"]
            )
            providers_view[key] = {
                "label": meta["label"],
                "default_base_url": meta["default_base_url"],
                "requires_api_key": meta["requires_api_key"],
                "has_api_key": has_key,
                "models": models,
                "notes": meta["notes"],
            }

        return {
            "provider": self.provider,
            "model": self.model,
            "ollama_base_url": self.ollama_base_url,
            "ollama_native_url": self.ollama_native_url,
            "embedding_model": self.embedding_model,
            "custom_base_url": self.custom_base_url,
            "ollama_installed_models": ollama_installed,
            "providers": providers_view,
        }
