# Handoff para Windows (RTX 5070 Ti + Camtasia)

Guía técnica y editorial para que el agente en **Windows** retome este proyecto, lo adapte al hardware con GPU NVIDIA (**RTX 5070 Ti**) y genere/grabe el proyecto de vídeo en **Camtasia**.

---

## 1. Contexto y estado actual del proyecto

Este prototipo nació como respuesta práctica a un caso real planteado en los comentarios del curso de C++ del canal `@0utKast`: una empresa de soporte informático con pólizas de horas, servicios pendientes/remotos, historial de incidencias y notas de voz de asesores.

Las **3 fases están implementadas, probadas y confirmadas en Git** (13/13 tests pasando + pruebas reales con Ollama y audio `.ogg`):

1. **Fase 1 — Core determinista + Borradores *Human-in-the-Loop* + Multi-modelo**
   - `app/services/polizas.py` y `app/services/bitacoras.py`: cálculo 100 % SQL/Python de `saldo_contable`, `horas_comprometidas`, `saldo_proyectado` y semáforos (`SALUDABLE`, `SALDO_BAJO`, `RIESGO_AGOTAMIENTO`, `ADEUDO`).
   - El agente **nunca descuenta horas ni hace matemáticas**: propone un `BORRADOR` editable y muestra la simulación `Antes → Después`; solo el clic humano en **Confirmar y Descontar** ejecuta la transacción SQL.
   - `app/agent/providers.py` y `app/agent/llm_client.py`: soporte en caliente para **Ollama** (local o remoto), **Google Gemini**, **OpenAI**, **OpenRouter** y endpoints OpenAI-compatible personalizados.
2. **Fase 2 — RAG Híbrido sin servidores vectoriales externos**
   - `app/rag/` (`embeddings.py`, `indexer.py`, `search.py`): **SQLite FTS5** (`unicode61 remove_diacritics 2`) para códigos exactos (`CRP20214`, `NOM157`, `SUSPECT`) + embeddings locales con **`nomic-embed-text:latest`** (768 dims en `BLOB`) + fusión **RRF (`k = 60`)**.
   - Aislamiento estricto: solo bitácoras `CONFIRMADA` entran en el índice; confirmar una nueva la indexa automáticamente.
   - 5.ª herramienta del agente (`buscar_casos_similares`) + pestaña **RAG Híbrido** en la UI para comparar `Híbrido (RRF)`, `Solo Léxico` y `Solo Semántico`.
3. **Fase 3 — Voz Local con `faster-whisper`**
   - `app/services/audio.py`: carga perezosa de `faster-whisper` (`small`), inyección automática de vocabulario desde SQLite (`build_domain_prompt` con nombres reales de clientes, sistemas y siglas CFDI/SAT), y decodificador `_decode_audio_16k_mono` vía `ffmpeg` (con fallback `PyAV` sin `metadata_errors`, resolviendo una incompatibilidad real con `av >= 19` en Python 3.14).
   - Endpoints `GET /api/audio/status` y `POST /api/audio/transcribe` + controles de micrófono (`MediaRecorder`) y subida de `.ogg`/`.m4a`/`.mp3`/`.wav` en el chat.

---

## 2. Puesta en marcha y adaptación en Windows (PowerShell)

### 2.1. Requisitos en Windows
1. **Python 3.11+** y **`uv`** (`winget install astral-sh.uv`).
2. **`ffmpeg`** en el `PATH` (`winget install Gyan.FFmpeg` y reiniciar la terminal).
3. **Ollama para Windows** instalado y ejecutándose (`http://127.0.0.1:11434`).

### 2.2. Instalación y verificación inicial
En PowerShell dentro de la carpeta clonada:

```powershell
Copy-Item .env.example .env
uv sync
uv run pytest -v
```

### 2.3. Descarga y ajuste de modelos para RTX 5070 Ti (`.env`)

1. **Embeddings obligatorios para Fase 2 (RAG):**
   ```powershell
   ollama pull nomic-embed-text
   ```
2. **Modelo LLM principal — evaluar `qwen4` vs. modelos que caben íntegros en 16 GB VRAM:**
   - La **RTX 5070 Ti** cuenta con **16 GB de VRAM** y `qwen4` (`qwen4:35b-a3b`) pesa **~36–37 GB** en 4 bits:
     - Si el PC tiene **48–64 GB de RAM del sistema**, Ollama puede ejecutar `qwen4` haciendo *CPU/GPU offload* de expertos MoE (más lento que caber en VRAM, pero viable para probarlo en el vídeo):
       ```powershell
       ollama pull qwen4
       ```
       Y en `.env`: `LLM_MODEL=qwen4`.
     - Si se busca **respuesta instantánea 100 % en los 16 GB de VRAM** de la RTX 5070 Ti para las tomas fluidas en vivo, usar `qwen3.5:9b`, `qwen3:14b` o `gemma4:latest` (`LLM_MODEL=qwen3.5:9b`) y aprovechar el modal **Cambiar modelo** de la propia web para comparar en vivo.
3. **Aceleración CUDA para `faster-whisper` (Fase 3) en `.env`:**
   - Configuración recomendada si los drivers CUDA/cuDNN están en el `PATH`:
     ```env
     WHISPER_MODEL=small
     WHISPER_DEVICE=cuda
     WHISPER_COMPUTE_TYPE=float16
     WHISPER_LANGUAGE=es
     ```
   - **Nota preventiva para el agente de Windows:** si `ctranslate2` falla al cargar `cublas64_*.dll` o `cudnn64_*.dll`, probar primero `WHISPER_DEVICE=auto` / `WHISPER_COMPUTE_TYPE=int8` (o añadir las DLLs de CUDA toolkit / `nvidia-cublas-cu12` y `nvidia-cudnn-cu12`). Comprobar con `GET /api/audio/status` y una prueba real de `/api/audio/transcribe` antes de grabar.

### 2.4. Arrancar la aplicación y comprobar en navegador

```powershell
uv run uvicorn app.main:app --reload --port 8000
```

Abrir **`http://127.0.0.1:8000`** (usar `127.0.0.1` o `localhost` para que `navigator.mediaDevices.getUserMedia` considere el origen como contexto seguro y permita usar el micrófono sin HTTPS).

### 2.5. Checklist de verificación para el agente de Windows
- [ ] `uv run pytest -v` pasa al 100 % (13/13 tests).
- [ ] `GET http://127.0.0.1:8000/api/rag/status` muestra `12/12 FTS5` y `12/12 Embeddings`.
- [ ] `POST http://127.0.0.1:8000/api/llm/test` responde `ok: true` con el modelo elegido.
- [ ] Probar subida de un audio `.ogg`/`.wav` o grabación de micrófono en `/api/audio/transcribe` verificando que `ffmpeg` está en `PATH` y Whisper transcribe con los nombres de sistemas/clientes.
- [ ] Probar en `http://127.0.0.1:8000` los botones rápidos y el botón **Reiniciar demo** antes de grabar.

---

## 3. Estructura sugerida del vídeo y proyecto de Camtasia (Windows)

Usa también **`DIARIO_INGENIERIA.md`** como fuente de guion: contiene los **bugs reales encontrados durante el desarrollo** y sus soluciones, que aportan muchísimo valor práctico al vídeo.

### Bloques recomendados para el proyecto `.tscproj`

1. **Bloque 1 — El caso real y por qué no construir 6 agentes a la vez**
   - Mostrar la pregunta original del suscriptor (6 agentes: omnicanal, marketing, bitácoras, cobranza por voz, soporte con TeamViewer, fiscal SAT).
   - Explicar la regla de oro: separar **lógica determinista** (SQL/estados/flags) de **razonamiento LLM**, evitar zonas de alto riesgo inicial (TeamViewer autónomo, asesoría fiscal directa) y empezar por el cimiento: **Bitácoras + Control de Pólizas**.
2. **Bloque 2 — Diseño del backend determinista (la trampa de los saldos)**
   - Enseñar el panel izquierdo de la web: el caso de **Constructora Horizonte del Bajío** (`10h` contratadas, `7.5h` consumidas = `+2.5h` contables, pero `3.5h` comprometidas en pendientes = `-1.0h` proyectadas -> `RIESGO_AGOTAMIENTO` + badge `Remoto activo`).
   - Explicar por qué el LLM **nunca** resta horas de cabeza ni confirma cambios sin **Human-in-the-Loop**.
3. **Bloque 3 — Demo en vivo Fase 1 + Multi-modelo flexible**
   - Dictar/escribir un reporte informal de servicio terminado -> ver cómo el agente llama a `buscar_clientes`, `obtener_estado_poliza` y `proponer_bitacora` -> revisar el borrador editable en el panel derecho con simulación `Antes → Después` -> pulsar **Confirmar y Descontar**.
   - Mostrar el modal **Cambiar modelo** (local en Ollama, remoto en LAN o nube Gemini/OpenAI/OpenRouter).
   - Usar **Reiniciar demo** al acabar la toma si se repite o se pasa al siguiente bloque.
4. **Bloque 4 — Demo en vivo Fase 2: ¿Ha muerto el RAG?**
   - Responder con hechos a la segunda duda del suscriptor: mostrar la pestaña **RAG Híbrido** en el panel derecho.
   - Comparar una búsqueda **léxica exacta** (`CRP20214` -> FTS5 BM25) frente a una búsqueda **semántica** (*"se fue la luz y no abre la base"* -> `nomic-embed-text` recupera la bitácora `#9` de estado `SUSPECT` sin compartir palabras clave) y la fusión **RRF**.
   - Lanzar la pregunta en el chat y ver cómo el agente actúa de **Copiloto Técnico** citando la bitácora `#9` y recomendando asignar el caso a **Luis Herrera**.
5. **Bloque 5 — Demo en vivo Fase 3: Notas de voz con Whisper local**
   - Grabar una nota de voz real con el micrófono (o subir un `.ogg` tipo WhatsApp) sobre *Clínica Dental Reforma* / *ERP Inventarios Pro*.
   - Destacar el truco del `initial_prompt` dinámico generado desde SQLite para que Whisper acierte siglas y nombres propios (`CONTPAQi`, `CFDI`, nombres de clientes).
6. **Bloque 6 — Cierre y lecciones reales de ingeniería (de `DIARIO_INGENIERIA.md`)**
   - Repasar los 4 tropiezos reales resueltos durante la creación:
     1. Tamaño real de `qwen4` (~37 GB) frente a hardware de 24 GB vs. 16 GB VRAM + offload.
     2. Tokens de razonamiento (`<think>`) consumiendo `max_tokens` en pings cortos o dejando el turno final vacío tras una tool.
     3. El LLM pasando `"None"` como texto en `fecha_servicio` durante el *tool calling*.
     4. Incompatibilidad de `faster-whisper 1.2.1` con `PyAV 19.1.0` (`metadata_errors="ignore"`) resuelta decodificando a PCM 16 kHz con `ffmpeg`.
   - Cómo esta base modular sirve tal cual para enchufar después un helpdesk omnicanal y el chat del futuro portal web de clientes.
