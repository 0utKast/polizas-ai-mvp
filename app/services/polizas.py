"""Cálculos deterministas de saldos de pólizas, alertas y búsqueda de clientes."""

from __future__ import annotations

import sqlite3
import unicodedata
from datetime import date
from typing import Any

from app.models.schemas import SemaforoPoliza


def normalizar_texto(texto: str) -> str:
    """Convierte a minúsculas y elimina acentos para comparaciones tolerantes."""
    nfkd = unicodedata.normalize("NFKD", texto or "")
    sin_acentos = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return " ".join(sin_acentos.lower().split())


def calcular_semaforo(
    *,
    saldo_contable: float,
    saldo_proyectado: float,
    por_vencer: bool,
) -> SemaforoPoliza:
    """Clasifica el estado de una póliza con reglas de negocio puras."""
    if saldo_contable < 0:
        return "ADEUDO"
    if saldo_proyectado <= 0:
        return "RIESGO_AGOTAMIENTO"
    if saldo_proyectado <= 2.0 or por_vencer:
        return "SALDO_BAJO"
    return "SALUDABLE"


def buscar_clientes(conn: sqlite3.Connection, query: str = "") -> list[dict[str, Any]]:
    """Busca clientes activos por nombre, RFC o contacto sin depender de acentos."""
    rows = conn.execute(
        """
        SELECT c.id, c.nombre, c.rfc, c.contacto, c.email,
               p.id AS poliza_id, p.nombre_plan, p.horas_contratadas, p.fecha_vencimiento
        FROM clientes c
        JOIN polizas p ON p.cliente_id = c.id AND p.activa = 1
        WHERE c.activo = 1
        ORDER BY c.nombre
        """
    ).fetchall()

    q_norm = normalizar_texto(query)
    if not q_norm:
        return [dict(r) for r in rows]

    tokens = q_norm.split()
    coincidencias: list[dict[str, Any]] = []
    for r in rows:
        haystack = normalizar_texto(f"{r['nombre']} {r['rfc']} {r['contacto']}")
        if all(tok in haystack for tok in tokens):
            coincidencias.append(dict(r))

    if not coincidencias and len(tokens) > 1:
        for r in rows:
            haystack = normalizar_texto(f"{r['nombre']} {r['rfc']} {r['contacto']}")
            if any(tok in haystack for tok in tokens):
                coincidencias.append(dict(r))

    return coincidencias


def obtener_estado_poliza(conn: sqlite3.Connection, cliente_id: int) -> dict[str, Any]:
    """Calcula en tiempo real el saldo contable, proyectado y servicios pendientes."""
    row = conn.execute(
        """
        SELECT c.id AS cliente_id, c.nombre AS cliente_nombre, c.rfc, c.contacto, c.email,
               p.id AS poliza_id, p.nombre_plan, p.horas_contratadas,
               p.fecha_inicio, p.fecha_vencimiento
        FROM clientes c
        JOIN polizas p ON p.cliente_id = c.id AND p.activa = 1
        WHERE c.id = ? AND c.activo = 1
        """,
        (cliente_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"No existe cliente activo con póliza vigente para cliente_id={cliente_id}")

    consumo_row = conn.execute(
        """
        SELECT COALESCE(SUM(duracion_horas), 0.0) AS total
        FROM bitacoras
        WHERE poliza_id = ? AND estado = 'CONFIRMADA'
        """,
        (row["poliza_id"],),
    ).fetchone()
    horas_consumidas = round(float(consumo_row["total"]), 2)

    pendientes_rows = conn.execute(
        """
        SELECT sp.id, sp.cliente_id, sp.sistema_id, s.nombre AS sistema_nombre,
               sp.asesor_asignado, sp.descripcion_problema, sp.horas_estimadas,
               sp.estado, sp.fecha_creacion
        FROM servicios_pendientes sp
        JOIN sistemas s ON s.id = sp.sistema_id
        WHERE sp.cliente_id = ? AND sp.estado IN ('PENDIENTE', 'EN_CURSO_REMOTO')
        ORDER BY sp.fecha_creacion ASC, sp.id ASC
        """,
        (cliente_id,),
    ).fetchall()
    servicios_pendientes = [dict(r) for r in pendientes_rows]

    horas_comprometidas = round(
        sum(float(sp["horas_estimadas"]) for sp in servicios_pendientes), 2
    )
    horas_contratadas = round(float(row["horas_contratadas"]), 2)
    saldo_contable = round(horas_contratadas - horas_consumidas, 2)
    saldo_proyectado = round(saldo_contable - horas_comprometidas, 2)

    vencimiento = date.fromisoformat(row["fecha_vencimiento"])
    dias_para_vencer = (vencimiento - date.today()).days
    por_vencer = dias_para_vencer <= 15
    tiene_servicio_remoto_activo = any(
        sp["estado"] == "EN_CURSO_REMOTO" for sp in servicios_pendientes
    )

    semaforo = calcular_semaforo(
        saldo_contable=saldo_contable,
        saldo_proyectado=saldo_proyectado,
        por_vencer=por_vencer,
    )

    return {
        "cliente_id": row["cliente_id"],
        "cliente_nombre": row["cliente_nombre"],
        "rfc": row["rfc"],
        "contacto": row["contacto"],
        "email": row["email"],
        "poliza_id": row["poliza_id"],
        "nombre_plan": row["nombre_plan"],
        "fecha_inicio": row["fecha_inicio"],
        "fecha_vencimiento": row["fecha_vencimiento"],
        "dias_para_vencer": dias_para_vencer,
        "por_vencer": por_vencer,
        "horas_contratadas": horas_contratadas,
        "horas_consumidas": horas_consumidas,
        "horas_comprometidas": horas_comprometidas,
        "saldo_contable": saldo_contable,
        "saldo_proyectado": saldo_proyectado,
        "tiene_servicio_remoto_activo": tiene_servicio_remoto_activo,
        "semaforo": semaforo,
        "servicios_pendientes": servicios_pendientes,
    }


def listar_dashboard_clientes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Devuelve el estado completo de póliza para todos los clientes activos."""
    rows = conn.execute(
        """
        SELECT c.id
        FROM clientes c
        JOIN polizas p ON p.cliente_id = c.id AND p.activa = 1
        WHERE c.activo = 1
        ORDER BY c.id ASC
        """
    ).fetchall()
    return [obtener_estado_poliza(conn, r["id"]) for r in rows]


def listar_alertas_polizas(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Devuelve clientes con adeudo, riesgo de agotamiento, saldo bajo o próximos a vencer."""
    prioridad = {"ADEUDO": 0, "RIESGO_AGOTAMIENTO": 1, "SALDO_BAJO": 2, "SALUDABLE": 3}
    todos = listar_dashboard_clientes(conn)
    alertas = [c for c in todos if c["semaforo"] != "SALUDABLE" or c["por_vencer"]]
    alertas.sort(key=lambda c: (prioridad[c["semaforo"]], c["saldo_proyectado"]))
    return alertas


def listar_sistemas(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Lista los sistemas registrados en catálogo."""
    rows = conn.execute(
        "SELECT id, nombre, version_actual FROM sistemas ORDER BY id ASC"
    ).fetchall()
    return [dict(r) for r in rows]
