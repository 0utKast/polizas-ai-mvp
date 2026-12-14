"""Gestión transaccional de borradores y confirmaciones de bitácoras."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from app.models.schemas import BitacoraDraftIn, BitacoraPatchIn
from app.services.polizas import (
    calcular_semaforo,
    normalizar_texto,
    obtener_estado_poliza,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def resolver_sistema_id(
    conn: sqlite3.Connection,
    *,
    sistema_id: int | None = None,
    sistema_nombre: str | None = None,
) -> int:
    """Resuelve un sistema por ID exacto o coincidencia aproximada de nombre."""
    sistemas = conn.execute("SELECT id, nombre FROM sistemas ORDER BY id ASC").fetchall()
    if not sistemas:
        raise ValueError("No hay sistemas configurados en la base de datos.")

    if sistema_id is not None:
        for s in sistemas:
            if s["id"] == sistema_id:
                return int(s["id"])
        raise ValueError(f"No existe sistema con id={sistema_id}")

    if sistema_nombre:
        objetivo = normalizar_texto(sistema_nombre)
        for s in sistemas:
            nombre_norm = normalizar_texto(s["nombre"])
            if objetivo in nombre_norm or nombre_norm in objetivo:
                return int(s["id"])
        tokens = [t for t in objetivo.split() if len(t) > 2]
        for s in sistemas:
            nombre_norm = normalizar_texto(s["nombre"])
            if any(tok in nombre_norm for tok in tokens):
                return int(s["id"])

    raise ValueError(
        "No se pudo identificar el sistema. Sistemas disponibles: "
        + ", ".join(f"{s['id']}: {s['nombre']}" for s in sistemas)
    )


def calcular_impacto_poliza(
    estado_actual: dict[str, Any],
    duracion_horas: float,
    servicio_pendiente_id: int | None = None,
) -> dict[str, Any]:
    """Simula el impacto en saldo contable y proyectado antes de confirmar."""
    horas = round(float(duracion_horas), 2)
    saldo_contable_antes = float(estado_actual["saldo_contable"])
    saldo_proyectado_antes = float(estado_actual["saldo_proyectado"])
    saldo_contable_despues = round(saldo_contable_antes - horas, 2)

    horas_liberadas = 0.0
    cierra_pendiente = False
    if servicio_pendiente_id is not None:
        for sp in estado_actual["servicios_pendientes"]:
            if sp["id"] == servicio_pendiente_id:
                cierra_pendiente = True
                horas_liberadas = round(float(sp["horas_estimadas"]), 2)
                break

    horas_comprometidas_despues = round(
        max(0.0, float(estado_actual["horas_comprometidas"]) - horas_liberadas), 2
    )
    saldo_proyectado_despues = round(saldo_contable_despues - horas_comprometidas_despues, 2)
    semaforo_despues = calcular_semaforo(
        saldo_contable=saldo_contable_despues,
        saldo_proyectado=saldo_proyectado_despues,
        por_vencer=bool(estado_actual["por_vencer"]),
    )

    return {
        "horas_a_descontar": horas,
        "saldo_contable_antes": saldo_contable_antes,
        "saldo_contable_despues": saldo_contable_despues,
        "saldo_proyectado_antes": saldo_proyectado_antes,
        "saldo_proyectado_despues": saldo_proyectado_despues,
        "cierra_servicio_pendiente": cierra_pendiente,
        "horas_liberadas_pendiente": horas_liberadas,
        "semaforo_despues": semaforo_despues,
    }


def _enriquecer_bitacora(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    if data["estado"] == "BORRADOR":
        estado_poliza = obtener_estado_poliza(conn, data["cliente_id"])
        data["impacto_poliza"] = calcular_impacto_poliza(
            estado_poliza,
            data["duracion_horas"],
            data["servicio_pendiente_id"],
        )
    else:
        data["impacto_poliza"] = None
    return data


def obtener_bitacora(conn: sqlite3.Connection, bitacora_id: int) -> dict[str, Any]:
    """Obtiene una bitácora por ID junto con nombres relacionados e impacto."""
    row = conn.execute(
        """
        SELECT b.*, c.nombre AS cliente_nombre, s.nombre AS sistema_nombre
        FROM bitacoras b
        JOIN clientes c ON c.id = b.cliente_id
        JOIN sistemas s ON s.id = b.sistema_id
        WHERE b.id = ?
        """,
        (bitacora_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"No existe bitácora con id={bitacora_id}")
    return _enriquecer_bitacora(conn, row)


def _normalizar_fecha_servicio(raw: str | None) -> str:
    """Devuelve fecha YYYY-MM-DD válida, usando hoy si el LLM envía None/'None'/'null'."""
    if not raw:
        return date.today().isoformat()
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none", "null", "hoy", "today", "n/a"}:
        return date.today().isoformat()
    try:
        return date.fromisoformat(cleaned[:10]).isoformat()
    except ValueError:
        return date.today().isoformat()


def crear_borrador_bitacora(
    conn: sqlite3.Connection,
    data: BitacoraDraftIn,
) -> dict[str, Any]:
    """Crea una bitácora en estado BORRADOR sin alterar todavía el saldo de la póliza."""
    estado_poliza = obtener_estado_poliza(conn, data.cliente_id)
    sistema_id = resolver_sistema_id(
        conn,
        sistema_id=data.sistema_id,
        sistema_nombre=data.sistema_nombre,
    )

    servicio_id = data.servicio_pendiente_id
    if servicio_id is not None:
        valido = any(sp["id"] == servicio_id for sp in estado_poliza["servicios_pendientes"])
        if not valido:
            servicio_id = None

    fecha_servicio = _normalizar_fecha_servicio(data.fecha_servicio)
    ahora = _utc_now_iso()

    cur = conn.execute(
        """
        INSERT INTO bitacoras (
            cliente_id, poliza_id, sistema_id, servicio_pendiente_id,
            asesor, fecha_servicio, duracion_horas, titulo,
            problema_reportado, diagnostico, solucion_aplicada,
            texto_original, estado, created_at, confirmed_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'BORRADOR', ?, NULL)
        """,
        (
            data.cliente_id,
            estado_poliza["poliza_id"],
            sistema_id,
            servicio_id,
            data.asesor.strip(),
            fecha_servicio,
            round(float(data.duracion_horas), 2),
            data.titulo.strip(),
            data.problema_reportado.strip(),
            data.diagnostico.strip(),
            data.solucion_aplicada.strip(),
            data.texto_original.strip(),
            ahora,
        ),
    )
    conn.commit()
    return obtener_bitacora(conn, int(cur.lastrowid))


def actualizar_borrador_bitacora(
    conn: sqlite3.Connection,
    bitacora_id: int,
    patch: BitacoraPatchIn,
) -> dict[str, Any]:
    """Permite al asesor editar un borrador antes de confirmarlo."""
    actual = obtener_bitacora(conn, bitacora_id)
    if actual["estado"] != "BORRADOR":
        raise RuntimeError(f"La bitácora {bitacora_id} ya está en estado {actual['estado']}.")

    updates = patch.model_dump(exclude_unset=True)
    if not updates:
        return actual

    if "sistema_id" in updates and updates["sistema_id"] is not None:
        resolver_sistema_id(conn, sistema_id=updates["sistema_id"])
    if "duracion_horas" in updates and updates["duracion_horas"] is not None:
        updates["duracion_horas"] = round(float(updates["duracion_horas"]), 2)

    allowed_cols = {
        "sistema_id",
        "servicio_pendiente_id",
        "asesor",
        "fecha_servicio",
        "duracion_horas",
        "titulo",
        "problema_reportado",
        "diagnostico",
        "solucion_aplicada",
    }
    fields = []
    values: list[Any] = []
    for k, v in updates.items():
        if k in allowed_cols:
            fields.append(f"{k} = ?")
            values.append(v.strip() if isinstance(v, str) else v)

    if fields:
        values.append(bitacora_id)
        conn.execute(f"UPDATE bitacoras SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()

    return obtener_bitacora(conn, bitacora_id)


def confirmar_bitacora(
    conn: sqlite3.Connection,
    bitacora_id: int,
    *,
    rag_native_url: str = "http://127.0.0.1:11434",
    rag_embedding_model: str = "nomic-embed-text:latest",
    enable_rag_embeddings: bool = True,
) -> dict[str, Any]:
    """Confirma un borrador en una transacción atómica, actualiza servicio e indexa en RAG."""
    actual = obtener_bitacora(conn, bitacora_id)
    if actual["estado"] != "BORRADOR":
        raise RuntimeError(
            f"No se puede confirmar la bitácora {bitacora_id}: estado actual {actual['estado']}."
        )

    ahora = _utc_now_iso()
    try:
        conn.execute("BEGIN")
        cur = conn.execute(
            """
            UPDATE bitacoras
            SET estado = 'CONFIRMADA', confirmed_at = ?
            WHERE id = ? AND estado = 'BORRADOR'
            """,
            (ahora, bitacora_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError(f"Conflicto al confirmar bitácora {bitacora_id}.")

        if actual["servicio_pendiente_id"] is not None:
            conn.execute(
                """
                UPDATE servicios_pendientes
                SET estado = 'COMPLETADO'
                WHERE id = ? AND cliente_id = ? AND estado IN ('PENDIENTE', 'EN_CURSO_REMOTO')
                """,
                (actual["servicio_pendiente_id"], actual["cliente_id"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    # Hook automático de Fase 2: indexar en FTS5 + Embeddings sin abortar la confirmación si falla Ollama
    from app.rag.indexer import indexar_bitacora

    rag_index = indexar_bitacora(
        conn,
        bitacora_id,
        native_url=rag_native_url,
        embedding_model=rag_embedding_model,
        enable_embeddings=enable_rag_embeddings,
    )

    return {
        "bitacora": obtener_bitacora(conn, bitacora_id),
        "estado_poliza": obtener_estado_poliza(conn, actual["cliente_id"]),
        "rag_index": rag_index,
    }


def descartar_bitacora(conn: sqlite3.Connection, bitacora_id: int) -> dict[str, Any]:
    """Descarta un borrador sin modificar saldos ni servicios pendientes."""
    actual = obtener_bitacora(conn, bitacora_id)
    if actual["estado"] != "BORRADOR":
        raise RuntimeError(
            f"No se puede descartar la bitácora {bitacora_id}: estado actual {actual['estado']}."
        )
    conn.execute(
        "UPDATE bitacoras SET estado = 'DESCARTADA' WHERE id = ? AND estado = 'BORRADOR'",
        (bitacora_id,),
    )
    conn.commit()
    return obtener_bitacora(conn, bitacora_id)


def listar_bitacoras(
    conn: sqlite3.Connection,
    *,
    estado: str | None = None,
    cliente_id: int | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Lista bitácoras ordenadas de la más reciente a la más antigua."""
    clauses = []
    params: list[Any] = []
    if estado:
        clauses.append("b.estado = ?")
        params.append(estado)
    if cliente_id is not None:
        clauses.append("b.cliente_id = ?")
        params.append(cliente_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    rows = conn.execute(
        f"""
        SELECT b.*, c.nombre AS cliente_nombre, s.nombre AS sistema_nombre
        FROM bitacoras b
        JOIN clientes c ON c.id = b.cliente_id
        JOIN sistemas s ON s.id = b.sistema_id
        {where_sql}
        ORDER BY b.id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [_enriquecer_bitacora(conn, r) for r in rows]
