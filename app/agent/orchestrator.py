"""Bucle agéntico con Tool Calling, trazas y separación de bloques <think>."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import date
from typing import Any

from app.agent.llm_client import build_openai_client
from app.agent.providers import RuntimeLLMConfig
from app.agent.tools import TOOLS_SCHEMA, execute_tool_call
from app.services.polizas import listar_sistemas

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)


def split_thinking(content: str) -> tuple[str, str | None]:
    """Separa razonamiento <think>...</think> de la respuesta visible al usuario."""
    if not content:
        return "", None

    thoughts = [m.strip() for m in _THINK_RE.findall(content) if m.strip()]
    cleaned = _THINK_RE.sub("", content).strip()

    # Caso borde: etiqueta <think> abierta sin cerrar por límite de tokens
    if "<think>" in cleaned.lower() and "</think>" not in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        extra_thought = cleaned[idx + 7 :].strip()
        if extra_thought:
            thoughts.append(extra_thought)
        cleaned = cleaned[:idx].strip()

    thinking = "\n\n".join(thoughts) if thoughts else None
    return cleaned, thinking


def build_system_prompt(conn: sqlite3.Connection, asesor: str) -> str:
    """Genera el prompt de sistema con el catálogo de sistemas y reglas estrictas."""
    sistemas = listar_sistemas(conn)
    sistemas_txt = ", ".join(f"{s['nombre']} (v{s['version_actual']})" for s in sistemas)
    hoy = date.today().isoformat()

    return (
        f"Eres el Asistente Interno de Bitácoras y Control de Pólizas de Servicio. "
        f"Hoy es {hoy}. El asesor conectado actualmente es '{asesor}'.\n\n"
        f"Sistemas que soportamos: {sistemas_txt}.\n\n"
        "REGLAS ESTRICTAS DE OPERACIÓN:\n"
        "1. DATOS VIVOS (SQL Tools): NUNCA calcules saldos ni inventes cifras, IDs de clientes o fechas. "
        "Usa `buscar_clientes`, `obtener_estado_poliza` y `listar_alertas_polizas` para saldos, pendientes y alertas.\n"
        "2. HISTORIAL TÉCNICO Y ASIGNACIONES (RAG Híbrido): Cuando te pregunten cómo se resolvió antes un error, "
        "si hemos tenido un problema parecido o qué asesor conviene asignar a un caso, usa `buscar_casos_similares`. "
        "Al responder con casos históricos, cita siempre el `#ID` de la bitácora, el sistema, la fecha y el asesor que la resolvió.\n"
        "3. Cuando pregunten por el saldo o estado de una empresa, distingue con total claridad:\n"
        "   - Saldo contable (horas contratadas menos bitácoras confirmadas).\n"
        "   - Horas comprometidas en servicios pendientes o en curso.\n"
        "   - Saldo proyectado (contable menos comprometidas), alertando si aparentemente tiene horas a favor "
        "pero los pendientes la agotan o la dejan en deuda.\n"
        "   - Si hay algún servicio con estado EN_CURSO_REMOTO, adviértelo explícitamente.\n"
        "4. Cuando el asesor reporte un servicio terminado (de forma breve o coloquial):\n"
        "   - Busca primero al cliente con `buscar_clientes` y consulta `obtener_estado_poliza` para ver "
        "si coincide con alguno de sus `servicios_pendientes`.\n"
        "   - Si falta un dato imprescindible (por ejemplo qué empresa fue o cuántas horas duró), "
        "pídeselo al asesor en una pregunta corta y NO llames todavía a `proponer_bitacora`.\n"
        "   - Si hay ambigüedad con varios clientes, enuméralos y pregunta cuál es.\n"
        "   - Cuando tengas cliente, sistema y duración, DEBES llamar INMEDIATAMENTE a `proponer_bitacora` "
        "con redacción técnica profesional (`titulo`, `problema_reportado`, `diagnostico`, `solucion_aplicada`). "
        "NO pidas confirmación por texto antes de llamar a `proponer_bitacora`, porque esa herramienta solo crea "
        "un BORRADOR editable y es el mecanismo obligatorio para mostrar la propuesta en el panel derecho.\n"
        "5. Después de crear el borrador con `proponer_bitacora`, indica brevemente al asesor que ya tiene el borrador "
        "y el impacto estimado en el panel derecho para revisarlo y pulsar 'Confirmar y Descontar'.\n"
        "6. Responde en español, de forma clara, directa y concisa."
    )


class AgentOrchestrator:
    """Orquesta conversaciones multi-turno con memoria de sesión en memoria."""

    def __init__(self, runtime_config: RuntimeLLMConfig, max_turns_history: int = 20) -> None:
        self.runtime_config = runtime_config
        self.max_turns_history = max_turns_history
        self._sessions: dict[str, list[dict[str, Any]]] = {}

    def reset_session(self, session_id: str | None = None) -> None:
        if session_id is None:
            self._sessions.clear()
        else:
            self._sessions.pop(session_id, None)

    def run_turn(
        self,
        conn: sqlite3.Connection,
        *,
        session_id: str,
        user_message: str,
        asesor: str,
    ) -> dict[str, Any]:
        """Ejecuta un turno completo con bucle de tool calling hasta producir respuesta."""
        history = self._sessions.setdefault(session_id, [])
        history.append({"role": "user", "content": user_message})

        if len(history) > self.max_turns_history:
            history[:] = history[-self.max_turns_history :]

        system_msg = {"role": "system", "content": build_system_prompt(conn, asesor)}
        working_messages: list[dict[str, Any]] = [system_msg, *history]

        client = build_openai_client(self.runtime_config, timeout=120.0)
        tool_traces: list[dict[str, Any]] = []
        pending_draft: dict[str, Any] | None = None
        thinking_chunks: list[str] = []

        t0 = time.perf_counter()
        final_reply = ""
        nudged_empty = False
        nudged_missing_draft = False
        last_step_reasoning = ""

        for _step in range(6):
            response = client.chat.completions.create(
                model=self.runtime_config.model,
                messages=working_messages,
                tools=TOOLS_SCHEMA,
                tool_choice="auto",
                temperature=0.2,
            )
            choice = response.choices[0].message
            raw_content = choice.content or ""
            cleaned_text, step_thought = split_thinking(raw_content)

            # Algunos proveedores (ej. Ollama con reasoning) devuelven reasoning separado
            extra_reasoning = getattr(choice, "reasoning", None) or getattr(
                choice, "reasoning_content", None
            )
            if isinstance(extra_reasoning, str) and extra_reasoning.strip():
                thinking_chunks.append(extra_reasoning.strip())
            if step_thought:
                thinking_chunks.append(step_thought)

            tool_calls = choice.tool_calls or []
            if not tool_calls:
                current_reasoning = (
                    extra_reasoning.strip()
                    if isinstance(extra_reasoning, str) and extra_reasoning.strip()
                    else (step_thought or "")
                )
                if current_reasoning:
                    last_step_reasoning = current_reasoning

                if cleaned_text and pending_draft is None and not nudged_missing_draft and _step < 5:
                    low = cleaned_text.lower()
                    if "borrador" in low and any(
                        marker in low
                        for marker in (
                            "panel derecho",
                            "confirmar y descontar",
                            "ha sido creado",
                            "he creado el borrador",
                        )
                    ):
                        nudged_missing_draft = True
                        working_messages.append({"role": "assistant", "content": cleaned_text})
                        working_messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Aún no has llamado a la herramienta `proponer_bitacora`, "
                                    "por lo que todavía no existe ningún borrador en el panel derecho. "
                                    "Llama ahora mismo a `proponer_bitacora` con los datos del servicio."
                                ),
                            }
                        )
                        continue

                if cleaned_text:
                    final_reply = cleaned_text
                elif pending_draft is not None:
                    imp = pending_draft.get("impacto_poliza") or {}
                    final_reply = (
                        f"He creado el borrador #{pending_draft['id']} para "
                        f"**{pending_draft['cliente_nombre']}** ({pending_draft['sistema_nombre']}, "
                        f"{pending_draft['duracion_horas']}h): «{pending_draft['titulo']}».\n\n"
                        f"Impacto estimado en póliza: saldo contable "
                        f"{imp.get('saldo_contable_antes')}h → {imp.get('saldo_contable_despues')}h "
                        f"y saldo proyectado {imp.get('saldo_proyectado_antes')}h → "
                        f"{imp.get('saldo_proyectado_despues')}h.\n\n"
                        "Revísalo en el panel derecho y pulsa **Confirmar y Descontar** para aplicarlo."
                    )
                elif not nudged_empty and _step < 5:
                    nudged_empty = True
                    working_messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Continúa: si te falta llamar a una herramienta (como `proponer_bitacora`), "
                                "hazlo ahora; si ya tienes todos los datos, emite la respuesta final visible "
                                "en español para el usuario."
                            ),
                        }
                    )
                    continue
                else:
                    final_reply = last_step_reasoning or "Listo."
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": cleaned_text or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in tool_calls
                ],
            }
            working_messages.append(assistant_msg)

            for tc in tool_calls:
                result, trace = execute_tool_call(
                    conn,
                    tool_name=tc.function.name,
                    raw_arguments=tc.function.arguments or "{}",
                    asesor=asesor,
                    texto_original=user_message,
                    rag_native_url=self.runtime_config.ollama_native_url,
                    rag_embedding_model=self.runtime_config.embedding_model,
                )
                tool_traces.append(trace)
                if tc.function.name == "proponer_bitacora" and trace["ok"]:
                    pending_draft = result

                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
        else:
            final_reply = (
                "Alcancé el límite de pasos de herramientas sin cerrar la respuesta. "
                "Por favor intenta reformular la solicitud con más detalle."
            )

        history.append({"role": "assistant", "content": final_reply})
        latency_ms = int((time.perf_counter() - t0) * 1000)

        return {
            "session_id": session_id,
            "reply": final_reply,
            "thinking": "\n\n---\n\n".join(thinking_chunks) if thinking_chunks else None,
            "provider": self.runtime_config.provider,
            "model": self.runtime_config.model,
            "latency_ms": latency_ms,
            "tool_traces": tool_traces,
            "pending_draft": pending_draft,
        }
