"""Aplicación FastAPI principal para el Asistente de Bitácoras y Pólizas."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent.llm_client import test_llm_connection
from app.agent.orchestrator import AgentOrchestrator
from app.agent.providers import RuntimeLLMConfig
from app.config import PROJECT_ROOT, get_settings
from app.db.database import db_session
from app.db.seed import seed_db
from app.models.schemas import (
    AudioStatusOut,
    AudioTranscriptionOut,
    BitacoraOut,
    BitacoraPatchIn,
    ChatRequestIn,
    ChatResetIn,
    ChatResponseOut,
    LLMConfigUpdateIn,
    RAGSearchIn,
)
from app.rag.indexer import obtener_estado_rag, reindexar_todas_confirmadas
from app.rag.search import buscar_casos_similares
from app.services.audio import (
    PayloadTooLargeError,
    WhisperTranscriber,
    build_domain_prompt,
)
from app.services.bitacoras import (
    actualizar_borrador_bitacora,
    confirmar_bitacora,
    descartar_bitacora,
    listar_bitacoras,
    obtener_bitacora,
)
from app.services.polizas import (
    listar_alertas_polizas,
    listar_dashboard_clientes,
    listar_sistemas,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    *,
    db_path: Path | str | None = None,
    runtime_config: RuntimeLLMConfig | None = None,
    env_path: Path | None = None,
    transcriber: WhisperTranscriber | None = None,
) -> FastAPI:
    """Fábrica de la app FastAPI (facilita pruebas aisladas y ejecución real)."""
    settings = get_settings()
    resolved_db = Path(db_path) if db_path is not None else settings.resolved_db_path()
    cfg = runtime_config or RuntimeLLMConfig.from_settings(settings)
    resolved_env = env_path or (PROJECT_ROOT / ".env")
    audio_engine = transcriber or WhisperTranscriber(
        model_name=settings.whisper_model,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
        default_language=settings.whisper_language,
        max_upload_mb=settings.whisper_max_upload_mb,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        seed_db(app_instance.state.db_path, force=False)
        with db_session(app_instance.state.db_path) as conn:
            rc_init: RuntimeLLMConfig = app_instance.state.runtime_config
            rag_st = obtener_estado_rag(conn, embedding_model=rc_init.embedding_model)
            if rag_st["fts_indexed"] < rag_st["total_confirmadas"]:
                reindexar_todas_confirmadas(
                    conn,
                    native_url=rc_init.ollama_native_url,
                    embedding_model=rc_init.embedding_model,
                )
        yield

    application = FastAPI(
        title="Asistente Interno de Bitácoras y Pólizas",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.db_path = resolved_db
    application.state.env_path = resolved_env
    application.state.runtime_config = cfg
    application.state.orchestrator = AgentOrchestrator(cfg)
    application.state.transcriber = audio_engine

    def get_db(request: Request) -> Iterator:
        with db_session(request.app.state.db_path) as conn:
            yield conn

    @application.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/api/health")
    def health(request: Request) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        return {
            "status": "ok",
            "provider": rc.provider,
            "model": rc.model,
        }

    @application.get("/api/dashboard")
    def get_dashboard(conn=Depends(get_db)) -> dict:
        return {
            "clientes": listar_dashboard_clientes(conn),
            "alertas": listar_alertas_polizas(conn),
            "sistemas": listar_sistemas(conn),
            "borradores": listar_bitacoras(conn, estado="BORRADOR", limit=10),
            "confirmadas": listar_bitacoras(conn, estado="CONFIRMADA", limit=15),
        }

    @application.post("/api/chat", response_model=ChatResponseOut)
    def post_chat(payload: ChatRequestIn, request: Request, conn=Depends(get_db)) -> dict:
        orch: AgentOrchestrator = request.app.state.orchestrator
        try:
            return orch.run_turn(
                conn,
                session_id=payload.session_id,
                user_message=payload.message,
                asesor=payload.asesor,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Error al consultar el modelo ({orch.runtime_config.provider}/{orch.runtime_config.model}): {exc}",
            ) from exc

    @application.post("/api/chat/reset")
    def post_chat_reset(payload: ChatResetIn, request: Request) -> dict:
        orch: AgentOrchestrator = request.app.state.orchestrator
        orch.reset_session(payload.session_id)
        return {"ok": True, "session_id": payload.session_id}

    @application.get("/api/bitacoras/{bitacora_id}", response_model=BitacoraOut)
    def get_bitacora_by_id(bitacora_id: int, conn=Depends(get_db)) -> dict:
        try:
            return obtener_bitacora(conn, bitacora_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.patch("/api/bitacoras/{bitacora_id}", response_model=BitacoraOut)
    def patch_bitacora(
        bitacora_id: int, payload: BitacoraPatchIn, conn=Depends(get_db)
    ) -> dict:
        try:
            return actualizar_borrador_bitacora(conn, bitacora_id, payload)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.post("/api/bitacoras/{bitacora_id}/confirmar")
    def post_confirmar_bitacora(
        bitacora_id: int, request: Request, conn=Depends(get_db)
    ) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        try:
            return confirmar_bitacora(
                conn,
                bitacora_id,
                rag_native_url=rc.ollama_native_url,
                rag_embedding_model=rc.embedding_model,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.post("/api/bitacoras/{bitacora_id}/descartar", response_model=BitacoraOut)
    def post_descartar_bitacora(bitacora_id: int, conn=Depends(get_db)) -> dict:
        try:
            return descartar_bitacora(conn, bitacora_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.get("/api/rag/status")
    def get_rag_status(request: Request, conn=Depends(get_db)) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        return obtener_estado_rag(conn, embedding_model=rc.embedding_model)

    @application.post("/api/rag/search")
    def post_rag_search(
        payload: RAGSearchIn, request: Request, conn=Depends(get_db)
    ) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        return buscar_casos_similares(
            conn,
            payload.query,
            sistema_nombre=payload.sistema_nombre,
            cliente_id=payload.cliente_id,
            limit=payload.limit,
            mode=payload.mode,
            native_url=rc.ollama_native_url,
            embedding_model=rc.embedding_model,
        )

    @application.post("/api/rag/reindex")
    def post_rag_reindex(request: Request, conn=Depends(get_db)) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        return reindexar_todas_confirmadas(
            conn,
            native_url=rc.ollama_native_url,
            embedding_model=rc.embedding_model,
        )

    @application.get("/api/audio/status", response_model=AudioStatusOut)
    def get_audio_status(request: Request) -> dict:
        engine: WhisperTranscriber = request.app.state.transcriber
        return engine.status()

    @application.post("/api/audio/transcribe", response_model=AudioTranscriptionOut)
    async def post_audio_transcribe(
        request: Request,
        file: UploadFile = File(...),
        language: str | None = Form(default=None),
        conn=Depends(get_db),
    ) -> dict:
        engine: WhisperTranscriber = request.app.state.transcriber
        raw_bytes = await file.read()
        domain_prompt = build_domain_prompt(conn)
        try:
            return engine.transcribe_bytes(
                raw_bytes,
                filename=file.filename or "nota_voz.webm",
                content_type=file.content_type,
                language=language,
                initial_prompt=domain_prompt,
            )
        except PayloadTooLargeError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Error al transcribir audio con faster-whisper: {exc}",
            ) from exc

    @application.post("/api/demo/reset")
    def post_demo_reset(request: Request) -> dict:
        seed_db(request.app.state.db_path, force=True)
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        with db_session(request.app.state.db_path) as conn:
            rag_info = reindexar_todas_confirmadas(
                conn,
                native_url=rc.ollama_native_url,
                embedding_model=rc.embedding_model,
            )
        request.app.state.orchestrator.reset_session(None)
        return {"ok": True, "rag": rag_info}

    @application.get("/api/llm/config")
    def get_llm_config(request: Request) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        return rc.to_public_dict()

    @application.post("/api/llm/config")
    def post_llm_config(payload: LLMConfigUpdateIn, request: Request) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        rc.update(payload, env_path=request.app.state.env_path)
        return rc.to_public_dict()

    @application.post("/api/llm/test")
    def post_llm_test(request: Request) -> dict:
        rc: RuntimeLLMConfig = request.app.state.runtime_config
        return test_llm_connection(rc)

    return application


app = create_app()
