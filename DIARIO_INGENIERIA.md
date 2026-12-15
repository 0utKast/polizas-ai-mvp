# Diario de Ingeniería — Prototipo Bitácoras & Pólizas IA (Fase 1)

Este documento recopila las decisiones de arquitectura, hallazgos de hardware, errores reales detectados en pruebas con modelos locales y soluciones aplicadas durante la construcción de la **Fase 1**, pensado como material base para el guion del vídeo explicativo.

---

## 1. Por qué empezamos por aquí (y no por los 6 agentes a la vez)

Un caso real de empresa de soporte con pólizas de horas suele llegar con una lista ambiciosa de 6 agentes (atención omnicanal, marketing, bitácoras, cobranza por voz, soporte con control remoto TeamViewer, asesoría fiscal del SAT).

**Decisión clave para el vídeo:**
- **Separar lo determinista de lo probabilístico (LLM):** calcular horas disponibles, detectar adeudos, marcar si hay una sesión de TeamViewer en curso o disparar un DM por palabra clave **no son problemas de IA**, son reglas de negocio en SQL/código.
- **Evitar zonas de alto riesgo en el primer MVP:** dar control remoto por TeamViewer a un agente autónomo o darle voz directa ante clientes sobre normativa fiscal del SAT conlleva riesgo operativo y legal innecesario al inicio.
- **Atacar el cuello de botella raíz:** si los asesores registran sus bitácoras al instante (pasando de una nota informal a un borrador técnico estructurado), los saldos de horas dejan de estar desfasados y se genera la base histórica limpia sobre la que luego correrá el RAG de soporte técnico (Fase 2).

---

## 2. Hallazgo real de hardware: `qwen4` vs. Mac M4 Pro de 24 GB

Durante la preparación del entorno comprobamos la ficha técnica de `qwen4` en Ollama (`qwen4:35b-a3b`):
- Aunque es un modelo MoE con ~3B de parámetros activos por token, los pesos cuantizados en 4 bits (`qwen4:latest` / `qwen4:35b-a3b-q4_K_M`) ocupan **~36–37 GB** y requieren **48–64 GB de RAM/VRAM** para ejecutarse con fluidez.
- Nuestro equipo de desarrollo actual es un **Apple M4 Pro con 24 GB de memoria unificada** y Ollama `0.40.22`. Intentar descargarlo y levantarlo aquí provocaría *swapping* masivo o fallo por memoria.

**Solución arquitectónica (tema excelente para el vídeo):**
1. En este Mac usamos **`qwen3.5:9b`** (6.1 GB) como modelo local por defecto (también tenemos disponibles `gemma4:latest` de 8.9 GB, `qwen3:14b` de 8.6 GB o `llama3.1:latest`).
2. Construimos una **capa multi-modelo agnóstica (`OpenAI-compatible`)** configurable tanto en `.env` como en caliente desde el modal **Cambiar modelo** de la UI:
   - **Ollama local** en el Mac (`127.0.0.1:11434/v1`).
   - **Ollama remoto en red local** (por ejemplo, apuntando a un PC de sobremesa con **RTX 5070 Ti + RAM del sistema** o servidor dedicado para correr `qwen4`).
   - **Proveedores en la nube** (**Google Gemini**, **OpenAI**, **OpenRouter** o endpoint personalizado) con prueba de conectividad en vivo (`Probar conexión`).

---

## 3. Reglas de oro de la arquitectura implementada

1. **El LLM nunca hace matemáticas:** `app/services/polizas.py` calcula con precisión:
   - `saldo_contable = horas_contratadas - horas_consumidas` (solo bitácoras `CONFIRMADA`).
   - `saldo_proyectado = saldo_contable - horas_comprometidas` (servicios `PENDIENTE` y `EN_CURSO_REMOTO`).
   - El caso trampa real del usuario (*"aparentemente tiene saldo a favor pero los pendientes lo dejan en deuda"*) queda modelado en el semáforo `RIESGO_AGOTAMIENTO`: por ejemplo, **Constructora Horizonte del Bajío** tiene `10h` contratadas, `7.5h` consumidas (`+2.5h` contables), pero `3.5h` comprometidas en 2 pendientes (`-1.0h` proyectadas).
2. **No contar doble al cerrar un servicio pendiente:** si una bitácora de `2.0h` cierra un servicio pendiente estimado en `2.0h`, `calcular_impacto_poliza()` descuenta `2.0h` del saldo contable (`+2.5h → +0.5h`) y libera las `2.0h` comprometidas (`saldo_proyectado` se mantiene en `-1.0h`, sin restar 4 horas por error).
3. **Human-in-the-Loop obligatorio:** el agente solo tiene acceso a la herramienta `proponer_bitacora`, que guarda filas en estado `BORRADOR`. Solo el clic humano en **Confirmar y Descontar** (`POST /api/bitacoras/{id}/confirmar`) ejecuta la transacción SQL que pasa la bitácora a `CONFIRMADA` y marca como `COMPLETADO` el servicio pendiente asociado.

---

## 4. Problemas reales encontrados durante la implementación y pruebas (y cómo se resolvieron)

Esta sección resume los fallos reales observados al probar con código y con **Ollama `qwen3.5:9b`** en vivo:

### Problema 1: El proxy del sistema (`HTTP_PROXY`) bloqueaba las llamadas a Ollama local
- **Síntoma:** Al probar conexión HTTP contra `127.0.0.1:11434`, el entorno devolvía bloqueo por proxy HTTP del sistema.
- **Solución:** En `app/agent/providers.py` y `app/agent/llm_client.py` detectamos si la URL apunta a `localhost`, `127.0.0.1` o una IP privada de red local (`is_local_or_lan_url`) y pasamos `httpx.Client(trust_env=False)` al cliente de `openai` y al descubrimiento de modelos de Ollama, manteniendo `trust_env=True` para APIs en la nube.

### Problema 2: Los modelos con razonamiento (*thinking tokens*) devolvían respuestas vacías en el test de conexión
- **Síntoma:** En la primera prueba de `test_llm_connection` con `qwen3.5:9b` y `max_tokens=32`, Ollama devolvió `ok: True` en `4.7 s`, pero `reply_preview: '(respuesta vacía)'`.
- **Causa:** `qwen3.5:9b` consume los primeros ~150–250 tokens en su traza interna de razonamiento (`reasoning`) antes de emitir el `"OK"` en `content`.
- **Solución:** Aumentamos `max_tokens=512` en el ping de prueba y añadimos respaldo para leer `reasoning` / `reasoning_content` si `content` viene vacío. Resultado tras el ajuste: `reply_preview: 'OK'` en `9.08 s`.

### Problema 3: El LLM enviaba el string literal `"None"` en campos opcionales de *Tool Calling*
- **Síntoma:** En la primera prueba real con `qwen3.5:9b`, al llamar a `proponer_bitacora` envió `"fecha_servicio": "None"` (texto literal en lugar de `null`). En Python `"None"` es verdadero, por lo que habría roto el `<input type="date">` del formulario en la web.
- **Solución:** Sanitización defensiva en `app/services/bitacoras.py` (`_normalizar_fecha_servicio` valida formato ISO y convierte `"none"`, `"null"` o valores inválidos a la fecha de hoy) y `_coerce_optional_int` en `app/agent/tools.py` para IDs opcionales.

### Problema 4: El modelo dudaba antes de crear el borrador o cerraba el último turno solo con `<think>`
- **Síntoma:**
  - En una ejecución intermedia (`20.1 s`), `qwen3.5:9b` buscó al cliente y su póliza, redactó la propuesta en texto y preguntó *"¿Deseo confirmar esta bitácora?"* en vez de llamar a `proponer_bitacora`.
  - En la ejecución previa (`29.5 s`), sí llamó a `proponer_bitacora`, pero al recibir el resultado devolvió únicamente razonamiento interno sin texto visible (quedando `"Listo."`).
- **Solución doble:**
  1. Endurecimos la regla en `build_system_prompt()` explicando que `proponer_bitacora` **es** la propuesta en borrador y debe invocarse directamente sin pedir permiso previo por texto.
  2. En `AgentOrchestrator.run_turn()`, si el modelo termina un turno tras crear `pending_draft` sin texto visible, el orquestador sintetiza automáticamente el resumen con ID del borrador, impacto `antes → después` y recordatorio de confirmar en el panel derecho.
- **Resultado verificado en prueba real final con `qwen3.5:9b`:**
  - Prueba 1 (consulta de saldo de Constructora Horizonte): `23.7 s`, ejecutó `buscar_clientes` + `obtener_estado_poliza`, reportó exactamente `+2.5h` contables, `-1.0h` proyectadas, `RIESGO_AGOTAMIENTO` y advirtió el servicio `EN_CURSO_REMOTO`.
  - Prueba 2 (reporte informal de 2h en CONTPAQi Nóminas): `47.6 s`, ejecutó `buscar_clientes` → `obtener_estado_poliza` → `proponer_bitacora` (asociando automáticamente `servicio_pendiente_id=2`), generó el borrador `#13` con `fecha_servicio: 2026-12-15` y, tras confirmar, la póliza pasó exactamente a `0.5h` contables y `-1.0h` proyectadas.

### Problema 5: Seguridad en la interfaz web (XSS y exposición de secretos)
- **Decisión:** Nunca inyectar respuestas del LLM o entradas del asesor con `innerHTML` (toda la UI construye nodos con `createElement` y `textContent`), y en `GET /api/llm/config` devolver únicamente `has_api_key: true/false` sin exponer nunca las claves de `.env`.

---

## 5. Fase 2 implementada: RAG Híbrido (SQLite FTS5 + Embeddings + RRF)

En la Fase 2 convertimos el asistente en **Copiloto de Soporte Técnico y Asignación** sin añadir infraestructura pesada (sin Pinecone, Chroma ni servidores vectoriales externos):

### Arquitectura elegida (y por qué)
1. **Rama léxica exacta (`SQLite FTS5` con `unicode61 remove_diacritics 2`):**
   - Indispensable en soporte técnico real: los códigos de error (`CRP20214`, `NOM157`, `10061`, `SUSPECT`, `CFDI 4.0`) no se deben buscar solo por "significado semántico". FTS5 + BM25 encuentra el código exacto en <1 ms.
2. **Rama semántica (`nomic-embed-text:latest` en Ollama, 768 dimensiones):**
   - Permite que una consulta en lenguaje coloquial (*"a un cliente se le fue la luz y su base de datos quedó dañada"*) recupere la bitácora `#9` (*"Recuperación de base de datos dañada por corte eléctrico — estado SUSPECT"*), incluso sin compartir las palabras técnicas clave.
   - Los vectores se almacenan en SQLite (`bitacoras_embeddings` como `BLOB` float32 con `struct`) y se comparan por similitud coseno en Python puro (`math.sqrt`), con latencia total de búsqueda híbrida de **~27 ms** incluyendo la llamada de embedding de consulta a Ollama.
3. **Fusión RRF (*Reciprocal Rank Fusion*, `k = 60`):**
   - Combina ambos rankings de forma robusta sin necesidad de calibrar escalas incompatibles (BM25 negativo vs. coseno `[0, 1]`).
4. **Reglas de integridad y degradación elegante:**
   - **Aislamiento de borradores:** solo las bitácoras en estado `CONFIRMADA` entran en `bitacoras_fts` y `bitacoras_embeddings`. Al confirmar una nueva bitácora en la UI, un hook la indexa automáticamente.
   - **Fallback sin Ollama:** si el endpoint de embeddings no está disponible, el buscador degrada automáticamente a `lexical_fallback` con FTS5 sin bloquear la aplicación ni la confirmación de pólizas.
   - **Sanitización FTS5:** `sanitize_fts_query` limpia signos de interrogación, dos puntos, barras y stopwords en español para evitar errores de sintaxis en `MATCH`.

### Resultados reales verificados en vivo (`nomic-embed-text:latest` + `qwen3.5:9b`)
- **Reindexación de las 12 bitácoras semilla:** `12/12` en FTS5 y `12/12` embeddings (`dim=768`).
- **Prueba semántica** (*"a un cliente se le fue la luz y su base de datos quedó dañada"*): Top-1 = bitácora `#9` (`sim=0.672`, `rrf=0.03279`, `matched_by=hybrid`).
- **Prueba léxica** (*"CRP20214"*): Top-1 = bitácora `#11` (`fts_rank=1`, complemento de pagos REP 2.0).
- **Prueba completa del agente (`qwen3.5:9b`, `30.8 s` totales / `27 ms` la tool):** ante *"A un cliente se le fue la luz y su base comercial no abre, ¿hemos resuelto algo parecido antes y a qué asesor se lo asignamos?"*, invocó `buscar_casos_similares`, citó la bitácora `#9` (`CONTPAQi Comercial Premium`, `2026-12-09`, `Logística y Fletes del Pacífico`), explicó la solución técnica (`modo EMERGENCY` + `DBCC CHECKDB`) y recomendó asignar el caso a **Luis Herrera**.

---

## 6. Fase 3 implementada: Voz Local con `faster-whisper`

En la Fase 3 añadimos entrada de voz completa (grabación directa desde el micrófono del navegador con `MediaRecorder` y subida de notas de voz `.ogg`/`.opus`/`.m4a`/`.mp3`/`.wav` como las de WhatsApp) sin depender de APIs externas de pago.

### Decisiones técnicas clave
1. **Motor `faster-whisper` (`ctranslate2` + carga perezosa):**
   - No requiere `torch`, arranca el servidor FastAPI al instante (carga el modelo `small` bajo demanda con `threading.Lock()` al recibir el primer audio) y funciona tanto en Mac (`device=auto`, `compute_type=int8`) como en PC con GPU NVIDIA (`cuda`, `float16`).
2. **Inyección dinámica de vocabulario desde SQLite (`build_domain_prompt`):**
   - Antes de transcribir, el backend consulta `clientes` activos y `sistemas` en SQLite y construye el `initial_prompt` de Whisper con nombres propios y siglas (`CONTPAQi Nóminas`, `ERP Inventarios Pro`, `Clínica Dental Reforma`, `CFDI 4.0`, `CRP20214`, `NOM157`). Esto evita errores fonéticos en nombres de empresas y productos.
3. **UX segura por defecto:**
   - La transcripción se coloca primero en el cuadro de texto para que el asesor pueda revisarla o corregirla antes de enviarla, con opción **Auto-enviar** para flujo manos libres.

### Problema real encontrado y resuelto: incompatibilidad `faster-whisper 1.2.1` + `PyAV 19.1.0` en Python 3.14
- **Síntoma:** Al probar la transcripción real de un archivo `.ogg`, `faster-whisper` lanzó:
  `TypeError: open() got an unexpected keyword argument 'metadata_errors'` en `faster_whisper/audio.py` (`av.open(input_file, mode="r", metadata_errors="ignore")`), porque `av 19.1.0` cambió la firma de `av.open`.
- **Solución:** Como `model.transcribe(...)` acepta directamente un `numpy.ndarray` float32 mono a 16 kHz, implementamos `_decode_audio_16k_mono()` en `app/services/audio.py` usando `ffmpeg` por `pipe:1` (y fallback a `av.open(path, mode="r")` + `AudioResampler` sin el argumento `metadata_errors`). De este modo evitamos tocar `faster-whisper` o degradar paquetes de Python 3.14 y soportamos cualquier formato multimedia moderno.

### Resultado real verificado de extremo a extremo (Audio `.ogg` → Whisper → Qwen 3.5 → Confirmación + RAG)
- **Audio de entrada:** nota de voz `.ogg` (Opus, `82.8 KB`, `8.81 s` en español).
- **Transcripción con `faster-whisper` (`small`, `int8`):** **`2.99 s`** (`language=es`, `prob=1.0`, `domain_prompt_used=True`). Reconoció con precisión exacta `"Clínica Dental Reforma"` y `"ERP Inventarios Pro"`.
- **Agente `qwen3.5:9b` (`35.6 s`):** ejecutó `buscar_clientes` → `obtener_estado_poliza` → `proponer_bitacora`, vinculó automáticamente el `servicio_pendiente_id=4`, pulió el texto y creó el borrador `#13` (`1.0h`).
- **Confirmación:** actualizó el saldo contable de `8.0h` a `7.0h` (proyectado `7.0h`) e indexó automáticamente la nueva bitácora en `FTS5` y `embeddings` (`{'indexed': True, 'fts': True, 'embedding': True}`).

---

## 7. Siguiente fase natural (cuando se lleve a producción)

- **Exposición omnicanal / portal de clientes:**
  - Reutilizar este mismo núcleo de backend, herramientas SQL, RAG híbrido y transcripción de notas de voz detrás de un *helpdesk* omnicanal (WhatsApp/Instagram/Web) con autenticación estricta por `cliente_id` y silencio automático determinista cuando `EN_CURSO_REMOTO` esté activo.
