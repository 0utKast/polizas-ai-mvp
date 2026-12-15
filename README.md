# Bitácoras & Pólizas IA — Fases 1, 2 y 3 (SQL + RAG Híbrido + Voz Whisper)

> Portal central de proyectos, tutoriales y lanzamientos: [videotutoriales.com](https://videotutoriales.com/)

Prototipo funcional de un **Asistente Interno de Bitácoras, Control de Pólizas y Copiloto Técnico** diseñado bajo una arquitectura híbrida y modular:

- **Backend determinista (`Python + FastAPI + SQLite`)**: calcula saldos contables, horas comprometidas en servicios pendientes, saldos proyectados, vencimientos y semáforos de alerta sin delegar matemáticas al LLM.
- **RAG Híbrido integrado (`SQLite FTS5 + Ollama nomic-embed-text + Fusión RRF`)**: combina búsqueda léxica exacta (códigos de error como `CRP20214`, `NOM157`, `SUSPECT`) con búsqueda semántica por embeddings (768 dims) e indexación automática al confirmar cada bitácora.
- **Entrada de voz local (`faster-whisper`)**: permite grabar notas desde el micrófono del navegador o subir audios `.ogg`/`.opus`/`.m4a`/`.mp3`/`.wav` con vocabulario de dominio inyectado desde SQLite (`initial_prompt`).
- **Capa agéntica multi-modelo (`OpenAI-compatible`)**: funciona en local con **Ollama** (`qwen3.5:9b`, `gemma4`, `qwen4` en equipos con 48–64 GB RAM/VRAM, etc.) o en la nube (**Gemini**, **OpenAI**, **OpenRouter**, o endpoint personalizado), configurable en `.env` y desde la interfaz web.
- **Confirmación humana (*Human-in-the-Loop*)**: el agente redacta la bitácora técnica estructurada en estado `BORRADOR` y muestra el impacto exacto en la póliza; ningún descuento de horas ni indexación RAG ocurre hasta que el asesor pulsa **Confirmar y Descontar**.

## Requisitos

- Python 3.11+ y [`uv`](https://docs.astral.sh/uv/)
- `ffmpeg` instalado en el sistema (recomendado para decodificar notas de voz `.ogg`/`.m4a`/`.webm`, con fallback en `PyAV`).
- Para ejecución local: [Ollama](https://ollama.com/) con un modelo con soporte de *tool calling* (por defecto `qwen3.5:9b` en Mac de 24 GB; o `qwen4` si se ejecuta en un equipo con >= 48 GB VRAM/RAM como una RTX 5070 Ti + RAM del sistema / servidor dedicado) y `nomic-embed-text:latest` para embeddings locales.

## Puesta en marcha

### macOS / Linux

```bash
cd /Volumes/MisAppsV/Local/polizas-ai-mvp
cp -n .env.example .env
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

### Windows (PowerShell)

```powershell
Copy-Item .env.example .env
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

> En Windows (`sys_platform == 'win32'`), `uv sync` instala automáticamente `nvidia-cublas-cu12` y `nvidia-cudnn-cu12` para ejecutar `faster-whisper` acelerado por CUDA (`WHISPER_DEVICE=cuda`, `WHISPER_COMPUTE_TYPE=float16`) con respaldo automático a `cpu/int8`, manteniendo intacta la compatibilidad en macOS y Linux.

Abrir en el navegador: `http://127.0.0.1:8000`

> Si vas a retomar el proyecto en **Windows con RTX 5070 Ti y Camtasia**, revisa la guía completa en [`HANDOFF_WINDOWS.md`](./HANDOFF_WINDOWS.md).

## Tests

```bash
uv run pytest -v
```

## Cambio rápido de modelo / proveedor

Puedes cambiar en caliente desde el botón **Cambiar modelo** en la cabecera de la aplicación web, o editando `.env`:

- **Ollama local (Mac M4 Pro 24 GB):** `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen3.5:9b`
- **Ollama remoto en PC con RTX 5070 Ti (para Qwen 4 / modelos grandes):** `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen4`, `OLLAMA_BASE_URL=http://<IP-DEL-PC>:11434/v1`
- **Google Gemini / OpenAI / OpenRouter:** seleccionar proveedor, introducir modelo (ej. `gemini-2.5-flash` o `gpt-4.1-mini`) y API key.

## Documentación del proceso (para vídeo)

Consulta [`DIARIO_INGENIERIA.md`](./DIARIO_INGENIERIA.md) para ver todas las decisiones de arquitectura, problemas reales encontrados durante la implementación y pruebas reales con modelos locales.
