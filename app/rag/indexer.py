"""Indexación automática y por lotes de bitácoras confirmadas (FTS5 + Embeddings)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from app.rag.embeddings import generate_embeddings, pack_vector


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def build_rag_text(row: sqlite3.Row | dict[str, Any]) -> str:
    """Construye el texto canónico de una bitácora para generar su embedding."""
    return (
        f"Sistema: {row['sistema_nombre']}\n"
        f"Título: {row['titulo']}\n"
        f"Problema reportado: {row['problema_reportado']}\n"
        f"Diagnóstico: {row['diagnostico']}\n"
        f"Solución aplicada: {row['solucion_aplicada']}"
    )


def _delete_from_indexes(conn: sqlite3.Connection, bitacora_id: int) -> None:
    conn.execute("DELETE FROM bitacoras_fts WHERE bitacora_id = ?", (bitacora_id,))
    conn.execute("DELETE FROM bitacoras_embeddings WHERE bitacora_id = ?", (bitacora_id,))


def _insert_fts(conn: sqlite3.Connection, row: sqlite3.Row | dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO bitacoras_fts (
            bitacora_id, sistema_nombre, titulo, problema_reportado, diagnostico, solucion_aplicada
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"],
            row["sistema_nombre"],
            row["titulo"],
            row["problema_reportado"],
            row["diagnostico"],
            row["solucion_aplicada"],
        ),
    )


def indexar_bitacora(
    conn: sqlite3.Connection,
    bitacora_id: int,
    *,
    native_url: str = "http://127.0.0.1:11434",
    embedding_model: str = "nomic-embed-text:latest",
    enable_embeddings: bool = True,
) -> dict[str, Any]:
    """Indexa una bitácora CONFIRMADA en FTS5 y, si está disponible, en embeddings."""
    row = conn.execute(
        """
        SELECT b.id, b.estado, b.titulo, b.problema_reportado, b.diagnostico,
               b.solucion_aplicada, s.nombre AS sistema_nombre
        FROM bitacoras b
        JOIN sistemas s ON s.id = b.sistema_id
        WHERE b.id = ?
        """,
        (bitacora_id,),
    ).fetchone()

    _delete_from_indexes(conn, bitacora_id)
    if row is None or row["estado"] != "CONFIRMADA":
        conn.commit()
        return {"indexed": False, "fts": False, "embedding": False, "reason": "not_confirmed"}

    _insert_fts(conn, row)
    emb_ok = False
    if enable_embeddings:
        vectors = generate_embeddings(
            [build_rag_text(row)],
            native_url=native_url,
            model=embedding_model,
        )
        if vectors and vectors[0]:
            vec = vectors[0]
            conn.execute(
                """
                INSERT OR REPLACE INTO bitacoras_embeddings
                    (bitacora_id, model, dim, vector, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (bitacora_id, embedding_model, len(vec), pack_vector(vec), _utc_now_iso()),
            )
            emb_ok = True

    conn.commit()
    return {"indexed": True, "fts": True, "embedding": emb_ok}


def reindexar_todas_confirmadas(
    conn: sqlite3.Connection,
    *,
    native_url: str = "http://127.0.0.1:11434",
    embedding_model: str = "nomic-embed-text:latest",
    enable_embeddings: bool = True,
) -> dict[str, Any]:
    """Reconstruye por completo los índices FTS5 y de embeddings en un lote."""
    rows = conn.execute(
        """
        SELECT b.id, b.titulo, b.problema_reportado, b.diagnostico,
               b.solucion_aplicada, s.nombre AS sistema_nombre
        FROM bitacoras b
        JOIN sistemas s ON s.id = b.sistema_id
        WHERE b.estado = 'CONFIRMADA'
        ORDER BY b.id ASC
        """
    ).fetchall()

    conn.execute("DELETE FROM bitacoras_fts")
    conn.execute("DELETE FROM bitacoras_embeddings")

    for row in rows:
        _insert_fts(conn, row)

    embeddings_indexed = 0
    embeddings_available = False
    if enable_embeddings and rows:
        texts = [build_rag_text(r) for r in rows]
        vectors = generate_embeddings(
            texts,
            native_url=native_url,
            model=embedding_model,
            timeout=30.0,
        )
        if vectors is not None:
            embeddings_available = True
            ahora = _utc_now_iso()
            for row, vec in zip(rows, vectors):
                if vec:
                    conn.execute(
                        """
                        INSERT INTO bitacoras_embeddings
                            (bitacora_id, model, dim, vector, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (row["id"], embedding_model, len(vec), pack_vector(vec), ahora),
                    )
                    embeddings_indexed += 1

    conn.commit()
    return {
        "total_confirmadas": len(rows),
        "fts_indexed": len(rows),
        "embeddings_indexed": embeddings_indexed,
        "embedding_model": embedding_model,
        "embeddings_available": embeddings_available,
    }


def obtener_estado_rag(conn: sqlite3.Connection, *, embedding_model: str) -> dict[str, Any]:
    """Devuelve métricas actuales de cobertura de los índices RAG."""
    total_confirmadas = conn.execute(
        "SELECT COUNT(*) AS c FROM bitacoras WHERE estado = 'CONFIRMADA'"
    ).fetchone()["c"]
    fts_indexed = conn.execute("SELECT COUNT(*) AS c FROM bitacoras_fts").fetchone()["c"]
    embeddings_indexed = conn.execute(
        "SELECT COUNT(*) AS c FROM bitacoras_embeddings"
    ).fetchone()["c"]

    return {
        "total_confirmadas": int(total_confirmadas),
        "fts_indexed": int(fts_indexed),
        "embeddings_indexed": int(embeddings_indexed),
        "embedding_model": embedding_model,
        "hybrid_ready": int(fts_indexed) > 0 and int(embeddings_indexed) > 0,
    }
