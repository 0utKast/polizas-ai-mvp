"""Definición y ejecución segura de herramientas (Tools) del agente."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from app.models.schemas import BitacoraDraftIn
from app.rag.search import buscar_casos_similares
from app.services.bitacoras import crear_borrador_bitacora
from app.services.polizas import (
    buscar_clientes,
    listar_alertas_polizas,
    obtener_estado_poliza,
)

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "buscar_clientes",
            "description": (
                "Busca empresas clientes activas por nombre parcial, RFC o contacto. "
                "Úsala siempre antes de consultar pólizas o proponer bitácoras cuando el asesor mencione un cliente."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Texto a buscar (p. ej. 'Horizonte', 'Norte', 'Pacífico'). Vacío para listar todos.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "obtener_estado_poliza",
            "description": (
                "Obtiene el cálculo exacto y determinista del saldo de horas de un cliente: "
                "horas contratadas, consumidas, comprometidas en servicios pendientes, saldo contable, "
                "saldo proyectado, vencimiento, semáforo y lista de servicios pendientes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cliente_id": {
                        "type": "integer",
                        "description": "ID numérico exacto del cliente obtenido con buscar_clientes.",
                    }
                },
                "required": ["cliente_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_alertas_polizas",
            "description": (
                "Lista todas las empresas con adeudo de horas, riesgo de agotamiento por servicios pendientes, "
                "saldo bajo o póliza próxima a vencer."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "proponer_bitacora",
            "description": (
                "Crea un BORRADOR de bitácora con redacción técnica pulida y calcula el impacto exacto en la póliza. "
                "NO descuenta horas todavía: el asesor confirmará manualmente en el panel derecho. "
                "Úsala únicamente cuando tengas cliente_id, sistema, duración en horas y descripción del trabajo realizado."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cliente_id": {
                        "type": "integer",
                        "description": "ID exacto del cliente.",
                    },
                    "sistema_nombre": {
                        "type": "string",
                        "description": "Nombre del sistema atendido (ej. 'CONTPAQi Nóminas', 'CONTPAQi Comercial Premium', 'CONTPAQi Contabilidad', 'ERP Inventarios Pro').",
                    },
                    "servicio_pendiente_id": {
                        "type": ["integer", "null"],
                        "description": "ID del servicio pendiente que se atendió y se cerrará al confirmar, o null si fue un soporte nuevo.",
                    },
                    "duracion_horas": {
                        "type": "number",
                        "description": "Duración del servicio en horas decimales (ej. 1.5 para una hora y media, 0.5 para 30 minutos).",
                    },
                    "titulo": {
                        "type": "string",
                        "description": "Título breve y profesional del servicio realizado.",
                    },
                    "problema_reportado": {
                        "type": "string",
                        "description": "Descripción clara y formal de la incidencia o solicitud del cliente.",
                    },
                    "diagnostico": {
                        "type": "string",
                        "description": "Causa raíz técnica identificada durante la atención.",
                    },
                    "solucion_aplicada": {
                        "type": "string",
                        "description": "Acciones técnicas realizadas y resultado verificado, con redacción profesional.",
                    },
                    "fecha_servicio": {
                        "type": ["string", "null"],
                        "description": "Fecha YYYY-MM-DD si se indicó; null para usar la fecha de hoy.",
                    },
                },
                "required": [
                    "cliente_id",
                    "sistema_nombre",
                    "duracion_horas",
                    "titulo",
                    "problema_reportado",
                    "diagnostico",
                    "solucion_aplicada",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "buscar_casos_similares",
            "description": (
                "Busca en el histórico de bitácoras confirmadas (RAG híbrido: texto exacto FTS5 + similitud semántica) "
                "incidencias técnicas similares ya resueltas, códigos de error (ej. CRP20214, NOM157, SUSPECT) "
                "y qué asesor las atendió para sugerir soluciones o asignaciones."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Descripción del problema, síntomas o código de error a buscar en el historial.",
                    },
                    "sistema_nombre": {
                        "type": ["string", "null"],
                        "description": "Filtro opcional por nombre de sistema (ej. 'CONTPAQi Comercial Premium'), o null para buscar en todos.",
                    },
                    "cliente_id": {
                        "type": ["integer", "null"],
                        "description": "Filtro opcional por ID de cliente si solo interesa su propio historial, o null.",
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "description": "Máximo de casos históricos a devolver (por defecto 4).",
                    },
                },
                "required": ["query"],
            },
        },
    },
]


def _summarize_tool_result(tool_name: str, result: Any) -> str:
    if isinstance(result, dict) and "error" in result:
        return f"Error: {result['error']}"
    if tool_name == "buscar_clientes":
        return f"{len(result)} cliente(s) encontrado(s)"
    if tool_name == "obtener_estado_poliza":
        return (
            f"{result['cliente_nombre']}: contable {result['saldo_contable']}h, "
            f"proyectado {result['saldo_proyectado']}h ({result['semaforo']})"
        )
    if tool_name == "listar_alertas_polizas":
        return f"{len(result)} póliza(s) con alerta"
    if tool_name == "proponer_bitacora":
        return f"Borrador #{result['id']} creado ({result['duracion_horas']}h, pendiente de confirmación)"
    if tool_name == "buscar_casos_similares":
        return f"{result['total_results']} caso(s) similar(es) ({result['mode_used']})"
    return "OK"


def _coerce_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip().lower()
        if not stripped or stripped in {"none", "null"}:
            return None
    return int(value)


def execute_tool_call(
    conn: sqlite3.Connection,
    *,
    tool_name: str,
    raw_arguments: str | dict[str, Any],
    asesor: str,
    texto_original: str,
    rag_native_url: str = "http://127.0.0.1:11434",
    rag_embedding_model: str = "nomic-embed-text:latest",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ejecuta una tool y devuelve (resultado_json_para_llm, traza_para_ui)."""
    t0 = time.perf_counter()
    try:
        args = (
            json.loads(raw_arguments)
            if isinstance(raw_arguments, str) and raw_arguments.strip()
            else (raw_arguments if isinstance(raw_arguments, dict) else {})
        )
    except json.JSONDecodeError as exc:
        elapsed = int((time.perf_counter() - t0) * 1000)
        err = {"error": f"Argumentos JSON inválidos: {exc}"}
        trace = {
            "tool": tool_name,
            "arguments": {},
            "duration_ms": elapsed,
            "ok": False,
            "summary": err["error"],
        }
        return err, trace

    ok = True
    try:
        if tool_name == "buscar_clientes":
            result: Any = buscar_clientes(conn, str(args.get("query", "")))
        elif tool_name == "obtener_estado_poliza":
            result = obtener_estado_poliza(conn, int(args["cliente_id"]))
        elif tool_name == "listar_alertas_polizas":
            result = listar_alertas_polizas(conn)
        elif tool_name == "proponer_bitacora":
            draft_in = BitacoraDraftIn(
                cliente_id=int(args["cliente_id"]),
                sistema_id=_coerce_optional_int(args.get("sistema_id")),
                sistema_nombre=args.get("sistema_nombre"),
                servicio_pendiente_id=_coerce_optional_int(args.get("servicio_pendiente_id")),
                asesor=asesor,
                fecha_servicio=args.get("fecha_servicio"),
                duracion_horas=float(args["duracion_horas"]),
                titulo=str(args["titulo"]),
                problema_reportado=str(args["problema_reportado"]),
                diagnostico=str(args["diagnostico"]),
                solucion_aplicada=str(args["solucion_aplicada"]),
                texto_original=texto_original,
            )
            result = crear_borrador_bitacora(conn, draft_in)
        elif tool_name == "buscar_casos_similares":
            raw_sis = args.get("sistema_nombre")
            sis_filter = (
                None
                if raw_sis is None or str(raw_sis).strip().lower() in {"", "none", "null"}
                else str(raw_sis).strip()
            )
            limit_val = _coerce_optional_int(args.get("limit")) or 4
            result = buscar_casos_similares(
                conn,
                str(args.get("query", "")),
                sistema_nombre=sis_filter,
                cliente_id=_coerce_optional_int(args.get("cliente_id")),
                limit=max(1, min(10, limit_val)),
                mode="hybrid",
                native_url=rag_native_url,
                embedding_model=rag_embedding_model,
            )
        else:
            ok = False
            result = {"error": f"Herramienta desconocida: {tool_name}"}
    except Exception as exc:
        ok = False
        result = {"error": str(exc)}

    elapsed = int((time.perf_counter() - t0) * 1000)
    trace = {
        "tool": tool_name,
        "arguments": args,
        "duration_ms": elapsed,
        "ok": ok,
        "summary": _summarize_tool_result(tool_name, result),
    }
    return result, trace
