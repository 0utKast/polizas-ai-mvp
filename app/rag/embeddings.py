"""Utilidades de embeddings con Ollama (/api/embed) y similitud coseno en Python puro."""

from __future__ import annotations

import math
import struct
from typing import Sequence

import httpx

from app.agent.providers import is_local_or_lan_url


def pack_vector(vec: Sequence[float]) -> bytes:
    """Serializa un vector de floats a binario float32 compacto."""
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> list[float]:
    """Deserializa un binario float32 a lista de floats."""
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Calcula similitud coseno segura entre dos vectores de igual dimensión."""
    if not a or len(a) != len(b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def generate_embeddings(
    texts: list[str],
    *,
    native_url: str,
    model: str,
    timeout: float = 20.0,
) -> list[list[float]] | None:
    """Solicita embeddings por lote a Ollama; devuelve None si no hay conexión."""
    if not texts:
        return []
    clean_url = native_url.rstrip("/")
    use_proxy = not is_local_or_lan_url(clean_url)
    try:
        with httpx.Client(trust_env=use_proxy, timeout=timeout) as client:
            resp = client.post(
                f"{clean_url}/api/embed",
                json={"model": model, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json()
            embeddings = data.get("embeddings")
            if isinstance(embeddings, list) and len(embeddings) == len(texts):
                return embeddings
    except Exception:
        return None
    return None
