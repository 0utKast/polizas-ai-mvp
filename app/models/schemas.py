"""Esquemas Pydantic de entrada, salida y trazas para API y agente."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SemaforoPoliza = Literal["ADEUDO", "RIESGO_AGOTAMIENTO", "SALDO_BAJO", "SALUDABLE"]
EstadoBitacora = Literal["BORRADOR", "CONFIRMADA", "DESCARTADA"]
EstadoServicio = Literal["PENDIENTE", "EN_CURSO_REMOTO", "COMPLETADO"]
LLMProviderName = Literal["ollama", "gemini", "openai", "openrouter", "custom"]


class ServicioPendienteOut(BaseModel):
    id: int
    cliente_id: int
    sistema_id: int
    sistema_nombre: str
    asesor_asignado: str
    descripcion_problema: str
    horas_estimadas: float
    estado: EstadoServicio
    fecha_creacion: str


class EstadoPolizaOut(BaseModel):
    cliente_id: int
    cliente_nombre: str
    rfc: str
    contacto: str
    email: str
    poliza_id: int
    nombre_plan: str
    fecha_inicio: str
    fecha_vencimiento: str
    dias_para_vencer: int
    por_vencer: bool
    horas_contratadas: float
    horas_consumidas: float
    horas_comprometidas: float
    saldo_contable: float
    saldo_proyectado: float
    tiene_servicio_remoto_activo: bool
    semaforo: SemaforoPoliza
    servicios_pendientes: list[ServicioPendienteOut] = Field(default_factory=list)


class ImpactoPolizaOut(BaseModel):
    horas_a_descontar: float
    saldo_contable_antes: float
    saldo_contable_despues: float
    saldo_proyectado_antes: float
    saldo_proyectado_despues: float
    cierra_servicio_pendiente: bool
    horas_liberadas_pendiente: float
    semaforo_despues: SemaforoPoliza


class BitacoraDraftIn(BaseModel):
    cliente_id: int
    sistema_id: int | None = None
    sistema_nombre: str | None = None
    servicio_pendiente_id: int | None = None
    asesor: str = Field(min_length=2, max_length=100)
    fecha_servicio: str | None = None
    duracion_horas: float = Field(gt=0, le=24)
    titulo: str = Field(min_length=3, max_length=200)
    problema_reportado: str = Field(min_length=3)
    diagnostico: str = Field(min_length=3)
    solucion_aplicada: str = Field(min_length=3)
    texto_original: str = Field(min_length=1)


class BitacoraPatchIn(BaseModel):
    sistema_id: int | None = None
    servicio_pendiente_id: int | None = None
    asesor: str | None = Field(default=None, min_length=2, max_length=100)
    fecha_servicio: str | None = None
    duracion_horas: float | None = Field(default=None, gt=0, le=24)
    titulo: str | None = Field(default=None, min_length=3, max_length=200)
    problema_reportado: str | None = Field(default=None, min_length=3)
    diagnostico: str | None = Field(default=None, min_length=3)
    solucion_aplicada: str | None = Field(default=None, min_length=3)


class BitacoraOut(BaseModel):
    id: int
    cliente_id: int
    cliente_nombre: str
    poliza_id: int
    sistema_id: int
    sistema_nombre: str
    servicio_pendiente_id: int | None
    asesor: str
    fecha_servicio: str
    duracion_horas: float
    titulo: str
    problema_reportado: str
    diagnostico: str
    solucion_aplicada: str
    texto_original: str
    estado: EstadoBitacora
    created_at: str
    confirmed_at: str | None
    impacto_poliza: ImpactoPolizaOut | None = None


class ChatRequestIn(BaseModel):
    session_id: str = Field(default="default", min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=6000)
    asesor: str = Field(default="Miguel Torres", min_length=2, max_length=100)


class ChatResetIn(BaseModel):
    session_id: str = Field(default="default", min_length=1, max_length=80)


class ToolTraceOut(BaseModel):
    tool: str
    arguments: dict[str, Any]
    duration_ms: int
    ok: bool
    summary: str


class ChatResponseOut(BaseModel):
    session_id: str
    reply: str
    thinking: str | None = None
    provider: str
    model: str
    latency_ms: int
    tool_traces: list[ToolTraceOut] = Field(default_factory=list)
    pending_draft: BitacoraOut | None = None


class LLMConfigUpdateIn(BaseModel):
    provider: LLMProviderName
    model: str = Field(min_length=1, max_length=200)
    ollama_base_url: str | None = None
    ollama_native_url: str | None = None
    custom_base_url: str | None = None
    api_key: str | None = None
    persist_to_env: bool = True


class RAGSearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    sistema_nombre: str | None = None
    cliente_id: int | None = None
    mode: Literal["hybrid", "lexical", "semantic"] = "hybrid"
    limit: int = Field(default=5, ge=1, le=20)


class AudioStatusOut(BaseModel):
    available: bool
    loaded: bool
    model: str
    device: str
    compute_type: str
    language: str
    max_upload_mb: int


class AudioTranscriptionOut(BaseModel):
    text: str
    language: str
    language_probability: float
    duration_seconds: float
    latency_ms: int
    model: str
    device: str
    domain_prompt_used: bool


