"""Tests de Fase 2: RAG híbrido (SQLite FTS5 + Embeddings + RRF) y API REST."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent.providers import RuntimeLLMConfig
from app.db.database import db_session
from app.db.seed import seed_db
from app.main import create_app
from app.models.schemas import BitacoraDraftIn
from app.rag.indexer import indexar_bitacora, obtener_estado_rag, reindexar_todas_confirmadas
from app.rag.search import buscar_casos_similares, sanitize_fts_query
from app.services.bitacoras import (
    confirmar_bitacora,
    crear_borrador_bitacora,
    descartar_bitacora,
)
from app.services.polizas import buscar_clientes


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "test_rag.db"
    seed_db(db_file, force=True)
    return db_file


def _fake_embedder(texts: list[str], **kwargs) -> list[list[float]]:
    """Genera embeddings deterministas de 4D para probar similitud y RRF sin red."""
    out: list[list[float]] = []
    for txt in texts:
        low = txt.lower()
        v = [
            1.0 if any(k in low for k in ("luz", "apagon", "electrico", "suspect", "dañada")) else 0.05,
            1.0 if any(k in low for k in ("crp20214", "rep", "pagos", "parcialidades")) else 0.05,
            1.0 if any(k in low for k in ("nom157", "curp", "nominas", "isr", "ptu")) else 0.05,
            1.0 if any(k in low for k in ("sql", "puerto", "1433", "indices", "tcp")) else 0.05,
        ]
        out.append(v)
    return out


def test_sanitize_fts_query_segura() -> None:
    q1 = sanitize_fts_query("¿Cómo corregir el error: CRP20214 / CFDI 4.0 en e.firma?")
    assert "CRP20214" in q1
    assert "CFDI" in q1
    assert "?" not in q1 and ":" not in q1 and "/" not in q1
    assert " OR " in q1


def test_busqueda_lexica_exacta_y_filtros(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        stats = reindexar_todas_confirmadas(conn, enable_embeddings=False)
        assert stats["total_confirmadas"] == 12
        assert stats["fts_indexed"] == 12
        assert stats["embeddings_indexed"] == 0

        res = buscar_casos_similares(
            conn,
            "error CRP20214 complemento de pagos",
            mode="lexical",
            enable_embeddings=False,
        )
        assert res["mode_used"] == "lexical"
        assert res["total_results"] >= 1
        assert "CRP20214" in res["results"][0]["problema_reportado"]
        assert res["results"][0]["asesor"] == "Miguel Torres"

        # Filtro por sistema excluye otros sistemas
        res_nom = buscar_casos_similares(
            conn,
            "CRP20214",
            sistema_nombre="CONTPAQi Nóminas",
            mode="lexical",
            enable_embeddings=False,
        )
        assert res_nom["total_results"] == 0


def test_busqueda_hibrida_rrf_y_aislamiento_borradores(
    seeded_db: Path, monkeypatch
) -> None:
    monkeypatch.setattr("app.rag.indexer.generate_embeddings", _fake_embedder)
    monkeypatch.setattr("app.rag.search.generate_embeddings", _fake_embedder)

    with db_session(seeded_db) as conn:
        stats = reindexar_todas_confirmadas(conn, enable_embeddings=True)
        assert stats["embeddings_indexed"] == 12

        # Consulta semántica pura sin palabras exactas ("apagón", "suspect", "dañada") -> usa "se fue la luz"
        res_sem = buscar_casos_similares(
            conn,
            "se fue la luz y no arranca",
            mode="hybrid",
            enable_embeddings=True,
        )
        assert res_sem["mode_used"] == "hybrid"
        assert res_sem["total_results"] >= 1
        top = res_sem["results"][0]
        assert "SUSPECT" in top["problema_reportado"]
        assert top["asesor"] == "Luis Herrera"
        assert top["semantic_rank"] == 1

        # Un BORRADOR o DESCARTADA nunca debe aparecer en RAG
        clinica = buscar_clientes(conn, "Dental")[0]
        borrador = crear_borrador_bitacora(
            conn,
            BitacoraDraftIn(
                cliente_id=clinica["id"],
                sistema_nombre="ERP Inventarios Pro",
                asesor="Ana Morales",
                duracion_horas=1.0,
                titulo="Error XYZ999 exclusivo de borrador",
                problema_reportado="Fallo XYZ999 en borrador sin confirmar.",
                diagnostico="Prueba de aislamiento.",
                solucion_aplicada="Pendiente.",
                texto_original="Prueba XYZ999",
            ),
        )
        # Intentar indexar un borrador no lo mete en FTS ni embeddings
        idx_res = indexar_bitacora(conn, borrador["id"], enable_embeddings=True)
        assert idx_res["indexed"] is False
        assert buscar_casos_similares(
            conn, "XYZ999", mode="lexical", enable_embeddings=False
        )["total_results"] == 0

        # Confirmar sí lo indexa automáticamente
        conf = confirmar_bitacora(conn, borrador["id"], enable_rag_embeddings=True)
        assert conf["rag_index"]["indexed"] is True
        assert conf["rag_index"]["fts"] is True
        assert conf["rag_index"]["embedding"] is True

        encontrado = buscar_casos_similares(
            conn, "XYZ999", mode="lexical", enable_embeddings=False
        )
        assert encontrado["total_results"] == 1
        assert encontrado["results"][0]["bitacora_id"] == borrador["id"]

        # Un borrador descartado tampoco entra
        descartado = crear_borrador_bitacora(
            conn,
            BitacoraDraftIn(
                cliente_id=clinica["id"],
                sistema_nombre="ERP Inventarios Pro",
                asesor="Ana Morales",
                duracion_horas=0.5,
                titulo="Error DESCARTADO777",
                problema_reportado="No debe indexarse DESCARTADO777.",
                diagnostico="Descarte.",
                solucion_aplicada="Nada.",
                texto_original="Descarte",
            ),
        )
        descartar_bitacora(conn, descartado["id"])
        assert buscar_casos_similares(
            conn, "DESCARTADO777", mode="lexical", enable_embeddings=False
        )["total_results"] == 0


def test_endpoints_rag_status_search_reindex(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.rag.indexer.generate_embeddings", _fake_embedder)
    monkeypatch.setattr("app.rag.search.generate_embeddings", _fake_embedder)

    db_file = tmp_path / "rag_api.db"
    env_file = tmp_path / ".env"
    rc = RuntimeLLMConfig(
        provider="ollama",
        model="qwen3.5:9b",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_native_url="http://127.0.0.1:11434",
        embedding_model="nomic-embed-text:latest",
    )
    app = create_app(db_path=db_file, runtime_config=rc, env_path=env_file)

    with TestClient(app) as client:
        st = client.get("/api/rag/status")
        assert st.status_code == 200
        st_json = st.json()
        assert st_json["total_confirmadas"] == 12
        assert st_json["fts_indexed"] == 12
        assert st_json["embeddings_indexed"] == 12

        sr = client.post(
            "/api/rag/search",
            json={"query": "error NOM157 CURP", "mode": "hybrid", "limit": 3},
        )
        assert sr.status_code == 200
        sr_json = sr.json()
        assert sr_json["total_results"] >= 1
        assert "NOM157" in sr_json["results"][0]["problema_reportado"]

        rx = client.post("/api/rag/reindex")
        assert rx.status_code == 200
        assert rx.json()["embeddings_indexed"] == 12
