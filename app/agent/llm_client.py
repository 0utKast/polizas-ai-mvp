"""Cliente OpenAI-compatible unificado para modelos locales (Ollama) y en la nube."""

from __future__ import annotations

import time
from typing import Any

import httpx
from openai import OpenAI

from app.agent.providers import RuntimeLLMConfig, is_local_or_lan_url


def build_openai_client(runtime_config: RuntimeLLMConfig, timeout: float = 120.0) -> OpenAI:
    """Construye un cliente OpenAI evitando que HTTP_PROXY bloquee endpoints locales."""
    base_url, api_key = runtime_config.resolved_connection()
    use_proxy = not is_local_or_lan_url(base_url)
    http_client = httpx.Client(trust_env=use_proxy, timeout=timeout)
    return OpenAI(
        base_url=base_url,
        api_key=api_key,
        http_client=http_client,
    )


def test_llm_connection(runtime_config: RuntimeLLMConfig) -> dict[str, Any]:
    """Ejecuta una prueba mínima de conectividad con el proveedor/modelo activo."""
    t0 = time.perf_counter()
    try:
        client = build_openai_client(runtime_config, timeout=30.0)
        resp = client.chat.completions.create(
            model=runtime_config.model,
            messages=[
                {"role": "system", "content": "Responde exactamente: OK"},
                {"role": "user", "content": "Ping"},
            ],
            max_tokens=512,
            temperature=0.0,
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        msg = resp.choices[0].message
        text = (msg.content or "").strip()
        if not text:
            reasoning = getattr(msg, "reasoning", None) or getattr(msg, "reasoning_content", None) or ""
            text = str(reasoning).strip()
        return {
            "ok": True,
            "provider": runtime_config.provider,
            "model": runtime_config.model,
            "latency_ms": elapsed_ms,
            "reply_preview": text[:120] or "(conexión verificada)",
        }
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": False,
            "provider": runtime_config.provider,
            "model": runtime_config.model,
            "latency_ms": elapsed_ms,
            "error": str(exc),
        }
