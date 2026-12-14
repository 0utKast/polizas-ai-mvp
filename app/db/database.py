"""Gestión de conexiones y esquema SQLite para Pólizas y Bitácoras."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    rfc TEXT NOT NULL,
    contacto TEXT NOT NULL,
    email TEXT NOT NULL,
    activo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sistemas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    version_actual TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS polizas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER NOT NULL,
    nombre_plan TEXT NOT NULL,
    horas_contratadas REAL NOT NULL,
    fecha_inicio TEXT NOT NULL,
    fecha_vencimiento TEXT NOT NULL,
    activa INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS servicios_pendientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER NOT NULL,
    sistema_id INTEGER NOT NULL,
    asesor_asignado TEXT NOT NULL,
    descripcion_problema TEXT NOT NULL,
    horas_estimadas REAL NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('PENDIENTE', 'EN_CURSO_REMOTO', 'COMPLETADO')),
    fecha_creacion TEXT NOT NULL,
    FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE CASCADE,
    FOREIGN KEY (sistema_id) REFERENCES sistemas(id)
);

CREATE TABLE IF NOT EXISTS bitacoras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER NOT NULL,
    poliza_id INTEGER NOT NULL,
    sistema_id INTEGER NOT NULL,
    servicio_pendiente_id INTEGER NULL,
    asesor TEXT NOT NULL,
    fecha_servicio TEXT NOT NULL,
    duracion_horas REAL NOT NULL,
    titulo TEXT NOT NULL,
    problema_reportado TEXT NOT NULL,
    diagnostico TEXT NOT NULL,
    solucion_aplicada TEXT NOT NULL,
    texto_original TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('BORRADOR', 'CONFIRMADA', 'DESCARTADA')),
    created_at TEXT NOT NULL,
    confirmed_at TEXT NULL,
    FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE CASCADE,
    FOREIGN KEY (poliza_id) REFERENCES polizas(id) ON DELETE CASCADE,
    FOREIGN KEY (sistema_id) REFERENCES sistemas(id),
    FOREIGN KEY (servicio_pendiente_id) REFERENCES servicios_pendientes(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_polizas_cliente ON polizas(cliente_id, activa);
CREATE INDEX IF NOT EXISTS idx_servicios_cliente ON servicios_pendientes(cliente_id, estado);
CREATE INDEX IF NOT EXISTS idx_bitacoras_poliza ON bitacoras(poliza_id, estado);
CREATE INDEX IF NOT EXISTS idx_bitacoras_cliente ON bitacoras(cliente_id, estado);

CREATE VIRTUAL TABLE IF NOT EXISTS bitacoras_fts USING fts5(
    bitacora_id UNINDEXED,
    sistema_nombre,
    titulo,
    problema_reportado,
    diagnostico,
    solucion_aplicada,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS bitacoras_embeddings (
    bitacora_id INTEGER PRIMARY KEY,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (bitacora_id) REFERENCES bitacoras(id) ON DELETE CASCADE
);
"""


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    """Abre una conexión SQLite con Row factory y llaves foráneas activas."""
    path = Path(db_path)
    if str(db_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Context manager que cierra la conexión al salir."""
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str | Path) -> None:
    """Crea todas las tablas e índices si no existen."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


def reset_db_tables(db_path: str | Path) -> None:
    """Elimina y recrea las tablas para reiniciar la base de datos de demo."""
    drop_sql = """
    PRAGMA foreign_keys = OFF;
    DROP TABLE IF EXISTS bitacoras_embeddings;
    DROP TABLE IF EXISTS bitacoras_fts;
    DROP TABLE IF EXISTS bitacoras;
    DROP TABLE IF EXISTS servicios_pendientes;
    DROP TABLE IF EXISTS polizas;
    DROP TABLE IF EXISTS sistemas;
    DROP TABLE IF EXISTS clientes;
    PRAGMA foreign_keys = ON;
    """
    with db_session(db_path) as conn:
        conn.executescript(drop_sql)
        conn.executescript(SCHEMA_SQL)
        conn.commit()
