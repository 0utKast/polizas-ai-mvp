"""Búsqueda híbrida (SQLite FTS5 BM25 + Embeddings Coseno) con fusión RRF."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from typing import Any, Literal

from app.rag.embeddings import cosine_similarity, generate_embeddings, unpack_vector
from app.services.bitacoras import resolver_sistema_id

SearchMode = Literal["hybrid", "lexical", "semantic"]

_STOPWORDS_ES = {
    "a", "al", "algo", "ante", "antes", "asi", "con", "como", "cual", "cuando",
    "de", "del", "desde", "donde", "dos", "el", "ella", "ellas", "ellos", "en",
    "entre", "era", "es", "esa", "ese", "eso", "esta", "este", "esto", "fue",
    "ha", "habia", "han", "he", "hemos", "hubo", "la", "las", "le", "les",
    "lo", "los", "mas", "me", "mi", "muy", "ni", "no", "nos", "o", "otra",
    "otro", "para", "pero", "por", "porque", "que", "quien", "se", "si", "sin",
    "sobre", "su", "sus", "tambien", "te", "tenia", "tiene", "tienen", "todo",
    "tu", "un", "una", "unas", "uno", "unos", "y", "ya",
}

_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ÿ]+")


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def sanitize_fts_query(raw_query: str) -> str:
    """Convierte texto libre (con signos o códigos) en una consulta FTS5 segura."""
    tokens = _TOKEN_RE.findall(raw_query or "")
    cleaned: list[str] = []
    seen: set[str] = set()

    for tok in tokens:
        norm = _strip_accents(tok).lower()
        if len(norm) < 2 or norm in _STOPWORDS_ES:
            continue
        if norm in seen:
            continue
        seen.add(norm)
        # Prefijo * para palabras largas (mejora variantes morfológicas); exacto para códigos cortos
        if len(tok) >= 5 and tok.isalpha():
            cleaned.append(f"{tok}*")
        else:
            cleaned.append(tok)

    if not cleaned:
        fallback = [t for t in tokens if len(t) >= 2]
        cleaned = fallback[:6]

    return " OR ".join(cleaned[:12])


def _fetch_bitacoras_map(
    conn: sqlite3.Connection,
    bitacora_ids: list[int],
) -> dict[int, dict[str, Any]]:
    if not bitacora_ids:
        return {}
    placeholders = ",".join("?" for _ in bitacora_ids)
    rows = conn.execute(
        f"""
        SELECT b.id AS bitacora_id, b.cliente_id, c.nombre AS cliente_nombre,
               b.sistema_id, s.nombre AS sistema_nombre, b.asesor,
               b.fecha_servicio, b.duracion_horas, b.titulo,
               b.problema_reportado, b.diagnostico, b.solucion_aplicada
        FROM bitacoras b
        JOIN clientes c ON c.id = b.cliente_id
        JOIN sistemas s ON s.id = b.sistema_id
        WHERE b.id IN ({placeholders}) AND b.estado = 'CONFIRMADA'
        """,
        bitacora_ids,
    ).fetchall()
    return {int(r["bitacora_id"]): dict(r) for r in rows}


def _lexical_search(
    conn: sqlite3.Connection,
    *,
    fts_query: str,
    sistema_id: int | None,
    cliente_id: int | None,
    top_k: int,
) -> list[dict[str, Any]]:
    if not fts_query:
        return []

    clauses = ["b.estado = 'CONFIRMADA'", "bitacoras_fts MATCH ?"]
    params: list[Any] = [fts_query]
    if sistema_id is not None:
        clauses.append("b.sistema_id = ?")
        params.append(sistema_id)
    if cliente_id is not None:
        clauses.append("b.cliente_id = ?")
        params.append(cliente_id)
    params.append(top_k)

    rows = conn.execute(
        f"""
        SELECT b.id AS bitacora_id, bm25(bitacoras_fts) AS bm25_score
        FROM bitacoras_fts
        JOIN bitacoras b ON b.id = bitacoras_fts.bitacora_id
        WHERE {' AND '.join(clauses)}
        ORDER BY bm25_score ASC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [
        {"bitacora_id": int(r["bitacora_id"]), "bm25": float(r["bm25_score"])}
        for r in rows
    ]


def _semantic_search(
    conn: sqlite3.Connection,
    *,
    query_vec: list[float],
    sistema_id: int | None,
    cliente_id: int | None,
    top_k: int,
    min_similarity: float = 0.25,
) -> list[dict[str, Any]]:
    clauses = ["b.estado = 'CONFIRMADA'"]
    params: list[Any] = []
    if sistema_id is not None:
        clauses.append("b.sistema_id = ?")
        params.append(sistema_id)
    if cliente_id is not None:
        clauses.append("b.cliente_id = ?")
        params.append(cliente_id)

    rows = conn.execute(
        f"""
        SELECT e.bitacora_id, e.vector
        FROM bitacoras_embeddings e
        JOIN bitacoras b ON b.id = e.bitacora_id
        WHERE {' AND '.join(clauses)}
        """,
        params,
    ).fetchall()

    scored: list[dict[str, Any]] = []
    for r in rows:
        sim = cosine_similarity(query_vec, unpack_vector(r["vector"]))
        if sim >= min_similarity:
            scored.append({"bitacora_id": int(r["bitacora_id"]), "similarity": sim})

    scored.sort(key=lambda item: item["similarity"], reverse=True)
    return scored[:top_k]


def buscar_casos_similares(
    conn: sqlite3.Connection,
    query: str,
    *,
    sistema_nombre: str | None = None,
    cliente_id: int | None = None,
    limit: int = 5,
    mode: SearchMode = "hybrid",
    native_url: str = "http://127.0.0.1:11434",
    embedding_model: str = "nomic-embed-text:latest",
    enable_embeddings: bool = True,
    rrf_k: int = 60,
) -> dict[str, Any]:
    """Busca casos históricos confirmados combinando FTS5 (BM25) + Embeddings (RRF)."""
    sistema_id: int | None = None
    sistema_filter_note: str | None = None
    if sistema_nombre and sistema_nombre.strip():
        try:
            sistema_id = resolver_sistema_id(conn, sistema_nombre=sistema_nombre.strip())
        except ValueError:
            sistema_filter_note = (
                f"No se reconoció '{sistema_nombre}' como sistema exacto; búsqueda realizada sin filtro de sistema."
            )

    pool_k = max(limit * 4, 20)
    fts_query = sanitize_fts_query(query)

    lexical_hits: list[dict[str, Any]] = []
    if mode in ("hybrid", "lexical"):
        lexical_hits = _lexical_search(
            conn,
            fts_query=fts_query,
            sistema_id=sistema_id,
            cliente_id=cliente_id,
            top_k=pool_k,
        )

    semantic_hits: list[dict[str, Any]] = []
    embeddings_used = False
    if mode in ("hybrid", "semantic") and enable_embeddings and query.strip():
        query_vecs = generate_embeddings(
            [query.strip()],
            native_url=native_url,
            model=embedding_model,
            timeout=10.0,
        )
        if query_vecs and query_vecs[0]:
            embeddings_used = True
            semantic_hits = _semantic_search(
                conn,
                query_vec=query_vecs[0],
                sistema_id=sistema_id,
                cliente_id=cliente_id,
                top_k=pool_k,
            )

    if mode == "semantic" and not embeddings_used:
        mode_used = "unavailable"
    elif mode == "hybrid" and not embeddings_used:
        mode_used = "lexical_fallback"
    else:
        mode_used = mode

    # Fusionar rankings con RRF (k = 60)
    combined: dict[int, dict[str, Any]] = {}
    for rank, item in enumerate(lexical_hits, start=1):
        bid = item["bitacora_id"]
        entry = combined.setdefault(
            bid,
            {"fts_rank": None, "semantic_rank": None, "semantic_similarity": None, "rrf_score": 0.0},
        )
        entry["fts_rank"] = rank
        entry["rrf_score"] += 1.0 / (rrf_k + rank)

    for rank, item in enumerate(semantic_hits, start=1):
        bid = item["bitacora_id"]
        entry = combined.setdefault(
            bid,
            {"fts_rank": None, "semantic_rank": None, "semantic_similarity": None, "rrf_score": 0.0},
        )
        entry["semantic_rank"] = rank
        entry["semantic_similarity"] = round(item["similarity"], 4)
        entry["rrf_score"] += 1.0 / (rrf_k + rank)

    if mode == "lexical":
        ordered_ids = [item["bitacora_id"] for item in lexical_hits[:limit]]
    elif mode == "semantic":
        ordered_ids = [item["bitacora_id"] for item in semantic_hits[:limit]]
    else:
        ordered_ids = [
            bid
            for bid, _meta in sorted(
                combined.items(),
                key=lambda kv: (
                    kv[1]["rrf_score"],
                    kv[1]["semantic_similarity"] or 0.0,
                    -(kv[1]["fts_rank"] or 9999),
                ),
                reverse=True,
            )[:limit]
        ]

    records = _fetch_bitacoras_map(conn, ordered_ids)
    results: list[dict[str, Any]] = []
    for bid in ordered_ids:
        rec = records.get(bid)
        if not rec:
            continue
        meta = combined[bid]
        if meta["fts_rank"] is not None and meta["semantic_rank"] is not None:
            matched_by = "hybrid"
        elif meta["fts_rank"] is not None:
            matched_by = "lexical"
        else:
            matched_by = "semantic"

        results.append(
            {
                **rec,
                "rrf_score": round(meta["rrf_score"], 5),
                "fts_rank": meta["fts_rank"],
                "semantic_rank": meta["semantic_rank"],
                "semantic_similarity": meta["semantic_similarity"],
                "matched_by": matched_by,
            }
        )

    return {
        "query": query,
        "fts_query": fts_query,
        "mode_requested": mode,
        "mode_used": mode_used,
        "filters": {
            "sistema_id": sistema_id,
            "sistema_nombre": sistema_nombre,
            "cliente_id": cliente_id,
            "note": sistema_filter_note,
        },
        "total_results": len(results),
        "results": results,
    }
