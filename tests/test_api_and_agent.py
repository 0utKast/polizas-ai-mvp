"""Tests de integración de API FastAPI, configuración LLM y bucle de Tool Calling."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent.orchestrator import split_thinking
from app.agent.providers import RuntimeLLMConfig
from app.main import create_app


def _make_mock_message(content: str = "", tool_calls: list | None = None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=content,
                    tool_calls=tool_calls or [],
                )
            )
        ]
    )


def _make_tool_call(call_id: str, name: str, args: dict):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(
            name=name,
            arguments=json.dumps(args, ensure_ascii=False),
        ),
    )


def test_split_thinking_limpia_bloques_think() -> None:
    raw = "<think>Analizando cliente y horas...</think>\n\nAquí está el resumen del saldo."
    cleaned, thought = split_thinking(raw)
    assert cleaned == "Aquí está el resumen del saldo."
    assert thought == "Analizando cliente y horas..."

    raw_unclosed = "<think>Pensando sin cerrar"
    cleaned2, thought2 = split_thinking(raw_unclosed)
    assert cleaned2 == ""
    assert thought2 == "Pensando sin cerrar"


def test_endpoints_dashboard_y_config_llm(tmp_path: Path) -> None:
    db_file = tmp_path / "api_test.db"
    env_file = tmp_path / ".env"
    rc = RuntimeLLMConfig(
        provider="ollama",
        model="qwen3.5:9b",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_native_url="http://127.0.0.1:11434",
    )
    app = create_app(db_path=db_file, runtime_config=rc, env_path=env_file)

    with TestClient(app) as client:
        dash = client.get("/api/dashboard")
        assert dash.status_code == 200
        body = dash.json()
        assert len(body["clientes"]) == 5
        assert len(body["sistemas"]) == 4
        assert len(body["alertas"]) >= 3

        # Cambiar modelo en caliente sin exponer API key
        upd = client.post(
            "/api/llm/config",
            json={
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "api_key": "secret-demo-key",
                "persist_to_env": True,
            },
        )
        assert upd.status_code == 200
        cfg = upd.json()
        assert cfg["provider"] == "gemini"
        assert cfg["model"] == "gemini-2.5-flash"
        assert cfg["providers"]["gemini"]["has_api_key"] is True
        assert "secret-demo-key" not in json.dumps(cfg)
        assert "GEMINI_API_KEY" in env_file.read_text(encoding="utf-8")


def test_flujo_chat_con_tools_y_confirmacion_mockeada(
    tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "chat_test.db"
    env_file = tmp_path / ".env"
    rc = RuntimeLLMConfig(
        provider="ollama",
        model="qwen3.5:9b",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_native_url="http://127.0.0.1:11434",
    )
    app = create_app(db_path=db_file, runtime_config=rc, env_path=env_file)

    # Simulamos 3 pasos del LLM: buscar_clientes -> proponer_bitacora -> respuesta final
    step_responses = iter(
        [
            _make_mock_message(
                content="<think>Busco al cliente Norte primero</think>",
                tool_calls=[_make_tool_call("c1", "buscar_clientes", {"query": "Norte"})],
            ),
            _make_mock_message(
                content="",
                tool_calls=[
                    _make_tool_call(
                        "c2",
                        "proponer_bitacora",
                        {
                            "cliente_id": 1,
                            "sistema_nombre": "CONTPAQi Comercial Premium",
                            "servicio_pendiente_id": 1,
                            "duracion_horas": 1.5,
                            "titulo": "Configuración de serie de facturación Monterrey",
                            "problema_reportado": "Se requería habilitar nueva serie y plantilla PDF para sucursal.",
                            "diagnostico": "Faltaba alta de concepto y formato personalizado.",
                            "solucion_aplicada": "Se configuró la serie en Comercial Premium y se probó emisión PDF.",
                        },
                    )
                ],
            ),
            _make_mock_message(
                content="He preparado el borrador de bitácora por 1.5h para Distribuidora Industrial del Norte. Revísalo y pulsa Confirmar en el panel derecho."
            ),
        ]
    )

    class FakeCompletions:
        def create(self, **kwargs):
            return next(step_responses)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr("app.agent.orchestrator.build_openai_client", lambda *a, **kw: fake_client)

    with TestClient(app) as client:
        chat_res = client.post(
            "/api/chat",
            json={
                "session_id": "test-1",
                "message": "Atendí a Norte 1.5h en Comercial Premium configurando la serie de Monterrey",
                "asesor": "Miguel Torres",
            },
        )
        assert chat_res.status_code == 200
        data = chat_res.json()
        assert data["thinking"] == "Busco al cliente Norte primero"
        assert len(data["tool_traces"]) == 2
        assert data["pending_draft"] is not None
        draft_id = data["pending_draft"]["id"]
        assert data["pending_draft"]["estado"] == "BORRADOR"

        # Confirmar desde endpoint
        conf = client.post(f"/api/bitacoras/{draft_id}/confirmar")
        assert conf.status_code == 200
        conf_data = conf.json()
        assert conf_data["bitacora"]["estado"] == "CONFIRMADA"
        assert conf_data["estado_poliza"]["horas_consumidas"] == 10.0
        assert conf_data["estado_poliza"]["saldo_contable"] == 10.0


def test_recuperacion_respuesta_vacia_con_reasoning_tras_tool(
    tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "rag_recovery.db"
    env_file = tmp_path / ".env"
    rc = RuntimeLLMConfig(
        provider="ollama",
        model="qwen3.5:9b",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_native_url="http://127.0.0.1:11434",
    )
    app = create_app(db_path=db_file, runtime_config=rc, env_path=env_file)

    def _msg_with_reasoning(content: str, reasoning: str = "", tool_calls: list | None = None):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=content,
                        reasoning=reasoning,
                        tool_calls=tool_calls or [],
                    )
                )
            ]
        )

    step_responses = iter(
        [
            _msg_with_reasoning(
                content="",
                tool_calls=[
                    _make_tool_call(
                        "c1",
                        "buscar_casos_similares",
                        {"query": "corte electrico", "limit": 2},
                    )
                ],
            ),
            # El modelo emite la respuesta dentro de reasoning y deja content vacío
            _msg_with_reasoning(
                content="",
                reasoning="Caso #9 resuelto por Luis Herrera mediante DBCC CHECKDB.",
            ),
            # La llamada de recuperación devuelve también content vacío -> fallback a reasoning
            _msg_with_reasoning(content="", reasoning=""),
        ]
    )

    class FakeCompletions:
        def create(self, **kwargs):
            return next(step_responses)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr("app.agent.orchestrator.build_openai_client", lambda *a, **kw: fake_client)

    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={
                "session_id": "rec-1",
                "message": "¿Hemos visto un caso de corte eléctrico?",
                "asesor": "Miguel Torres",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert "Luis Herrera" in body["reply"]
        assert body["reply"] != "Listo."


def test_guardrail_alucinacion_borrador_sin_tool_fuerza_proponer_bitacora(
    tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "guardrail_draft.db"
    env_file = tmp_path / ".env"
    rc = RuntimeLLMConfig(
        provider="ollama",
        model="qwen3.5:9b",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_native_url="http://127.0.0.1:11434",
    )
    app = create_app(db_path=db_file, runtime_config=rc, env_path=env_file)

    step_responses = iter(
        [
            # El modelo afirma haber creado el borrador sin haber llamado proponer_bitacora
            _make_mock_message(
                content="El borrador de bitácora ha sido creado exitosamente. Revisa el panel derecho y pulsa Confirmar y Descontar."
            ),
            # El guardrail lo corrige manteniendo las tools disponibles
            _make_mock_message(
                content="",
                tool_calls=[
                    _make_tool_call(
                        "c_fix",
                        "proponer_bitacora",
                        {
                            "cliente_id": 1,
                            "sistema_nombre": "CONTPAQi Comercial Premium",
                            "duracion_horas": 1.0,
                            "titulo": "Ajuste de serie Monterrey",
                            "problema_reportado": "Falta serie de facturación.",
                            "diagnostico": "No estaba dada de alta la serie.",
                            "solucion_aplicada": "Se configuró la serie correctamente.",
                        },
                    )
                ],
            ),
            _make_mock_message(content="Borrador creado correctamente en el panel derecho."),
        ]
    )

    class FakeCompletions:
        def create(self, **kwargs):
            assert kwargs.get("tools") is not None
            return next(step_responses)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr("app.agent.orchestrator.build_openai_client", lambda *a, **kw: fake_client)

    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={
                "session_id": "guard-1",
                "message": "Atendí a Norte 1 hora en Comercial Premium",
                "asesor": "Miguel Torres",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["pending_draft"] is not None
        assert body["pending_draft"]["estado"] == "BORRADOR"
        assert any(t["tool"] == "proponer_bitacora" and t["ok"] for t in body["tool_traces"])
