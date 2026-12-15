(() => {
  const SESSION_ID = "sesion-principal";

  const state = {
    dashboard: null,
    llmConfig: null,
    currentDraft: null,
    busy: false,
  };

  const els = {
    activeModelLabel: document.getElementById("active-model-label"),
    alertsCountChip: document.getElementById("alerts-count-chip"),
    clientsList: document.getElementById("clients-list"),
    chatFeed: document.getElementById("chat-feed"),
    chatForm: document.getElementById("chat-form"),
    chatInput: document.getElementById("chat-input"),
    asesorSelect: document.getElementById("asesor-select"),
    btnSendChat: document.getElementById("btn-send-chat"),
    btnResetChat: document.getElementById("btn-reset-chat"),
    btnResetDemo: document.getElementById("btn-reset-demo"),
    draftStatusChip: document.getElementById("draft-status-chip"),
    draftEmpty: document.getElementById("draft-empty"),
    draftForm: document.getElementById("draft-form"),
    draftId: document.getElementById("draft-id"),
    draftCliente: document.getElementById("draft-cliente"),
    draftHoras: document.getElementById("draft-horas"),
    draftSistema: document.getElementById("draft-sistema"),
    draftFecha: document.getElementById("draft-fecha"),
    draftTitulo: document.getElementById("draft-titulo"),
    draftProblema: document.getElementById("draft-problema"),
    draftDiagnostico: document.getElementById("draft-diagnostico"),
    draftSolucion: document.getElementById("draft-solucion"),
    impactContable: document.getElementById("impact-contable"),
    impactProyectado: document.getElementById("impact-proyectado"),
    impactNote: document.getElementById("impact-note"),
    btnDiscardDraft: document.getElementById("btn-discard-draft"),
    btnSaveDraft: document.getElementById("btn-save-draft"),
    btnConfirmDraft: document.getElementById("btn-confirm-draft"),
    historyList: document.getElementById("history-list"),
    llmDialog: document.getElementById("llm-dialog"),
    llmForm: document.getElementById("llm-form"),
    btnOpenLlmModal: document.getElementById("btn-open-llm-modal"),
    btnCloseLlmModal: document.getElementById("btn-close-llm-modal"),
    llmProvider: document.getElementById("llm-provider"),
    llmModelSelect: document.getElementById("llm-model-select"),
    llmModelInput: document.getElementById("llm-model-input"),
    llmOllamaUrl: document.getElementById("llm-ollama-url"),
    llmCustomUrl: document.getElementById("llm-custom-url"),
    llmApiKey: document.getElementById("llm-api-key"),
    llmPersist: document.getElementById("llm-persist"),
    fieldOllamaUrl: document.getElementById("field-ollama-url"),
    fieldCustomUrl: document.getElementById("field-custom-url"),
    fieldApiKey: document.getElementById("field-api-key"),
    apiKeyStatus: document.getElementById("api-key-status"),
    providerNotes: document.getElementById("provider-notes"),
    llmTestResult: document.getElementById("llm-test-result"),
    btnTestLlm: document.getElementById("btn-test-llm"),
    toast: document.getElementById("toast"),
    tabBtnConfirm: document.getElementById("tab-btn-confirm"),
    tabBtnRag: document.getElementById("tab-btn-rag"),
    tabPanelConfirm: document.getElementById("tab-panel-confirm"),
    tabPanelRag: document.getElementById("tab-panel-rag"),
    ragStatusText: document.getElementById("rag-status-text"),
    btnRagReindex: document.getElementById("btn-rag-reindex"),
    ragSearchForm: document.getElementById("rag-search-form"),
    ragQuery: document.getElementById("rag-query"),
    ragMode: document.getElementById("rag-mode"),
    ragSistema: document.getElementById("rag-sistema"),
    btnRagSearch: document.getElementById("btn-rag-search"),
    ragResultsMeta: document.getElementById("rag-results-meta"),
    ragResultsList: document.getElementById("rag-results-list"),
    btnRecordAudio: document.getElementById("btn-record-audio"),
    btnUploadAudio: document.getElementById("btn-upload-audio"),
    audioFileInput: document.getElementById("audio-file-input"),
    voiceAutoSend: document.getElementById("voice-auto-send"),
    voiceStatus: document.getElementById("voice-status"),
  };

  let mediaRecorder = null;
  let mediaStream = null;
  let audioChunks = [];
  let recordTimer = null;
  let recordSeconds = 0;

  function showToast(message) {
    els.toast.textContent = message;
    els.toast.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => {
      els.toast.classList.add("hidden");
    }, 3600);
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `Error HTTP ${resp.status}`);
    }
    return data;
  }

  function createEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function renderClients() {
    const dash = state.dashboard;
    if (!dash) return;
    els.alertsCountChip.textContent = `${dash.alertas.length} alerta(s)`;
    els.clientsList.replaceChildren();

    dash.clientes.forEach((cli) => {
      const card = createEl("article", "client-card");

      const top = createEl("div", "client-card-top");
      top.appendChild(createEl("div", "client-name", cli.cliente_nombre));

      const badges = createEl("div");
      badges.appendChild(createEl("span", `badge badge-${cli.semaforo}`, cli.semaforo.replace("_", " ")));
      if (cli.tiene_servicio_remoto_activo) {
        badges.appendChild(createEl("span", "badge badge-REMOTO", "Remoto activo"));
      }
      top.appendChild(badges);
      card.appendChild(top);

      card.appendChild(
        createEl(
          "div",
          "client-meta",
          `${cli.nombre_plan} · Vence en ${cli.dias_para_vencer} días (${cli.fecha_vencimiento})`
        )
      );

      const total = Math.max(cli.horas_contratadas, 0.1);
      const usedPct = Math.min(100, (cli.horas_consumidas / total) * 100);
      const commPct = Math.min(100 - usedPct, (cli.horas_comprometidas / total) * 100);

      const track = createEl("div", "progress-track");
      const usedBar = createEl("div", "progress-used");
      usedBar.style.width = `${usedPct}%`;
      const commBar = createEl("div", "progress-committed");
      commBar.style.width = `${commPct}%`;
      track.append(usedBar, commBar);
      card.appendChild(track);

      const nums = createEl("div", "client-numbers");
      nums.appendChild(createEl("span", null, `Contable: ${cli.saldo_contable}h / ${cli.horas_contratadas}h`));
      nums.appendChild(createEl("span", null, `Proyectado: ${cli.saldo_proyectado}h`));
      card.appendChild(nums);

      if (cli.servicios_pendientes.length > 0) {
        const pendBox = createEl("div", "pending-mini");
        const titles = cli.servicios_pendientes
          .map((sp) => `• [${sp.estado}] ${sp.sistema_nombre} (${sp.horas_estimadas}h)`)
          .join("\n");
        pendBox.textContent = titles;
        pendBox.style.whiteSpace = "pre-line";
        card.appendChild(pendBox);
      }

      els.clientsList.appendChild(card);
    });
  }

  function renderSystemOptions() {
    if (!state.dashboard) return;
    els.draftSistema.replaceChildren();
    const prevRagSys = els.ragSistema.value;
    els.ragSistema.replaceChildren(createEl("option", null, "Todos los sistemas"));
    els.ragSistema.firstChild.value = "";
    state.dashboard.sistemas.forEach((sys) => {
      const opt = createEl("option", null, `${sys.nombre} (v${sys.version_actual})`);
      opt.value = String(sys.id);
      els.draftSistema.appendChild(opt);

      const ragOpt = createEl("option", null, sys.nombre);
      ragOpt.value = sys.nombre;
      els.ragSistema.appendChild(ragOpt);
    });
    if (prevRagSys) els.ragSistema.value = prevRagSys;
  }

  function switchRightTab(tab) {
    const isConfirm = tab === "confirm";
    els.tabBtnConfirm.classList.toggle("is-active", isConfirm);
    els.tabBtnRag.classList.toggle("is-active", !isConfirm);
    els.tabBtnConfirm.setAttribute("aria-selected", String(isConfirm));
    els.tabBtnRag.setAttribute("aria-selected", String(!isConfirm));
    els.tabPanelConfirm.classList.toggle("hidden", !isConfirm);
    els.tabPanelRag.classList.toggle("hidden", isConfirm);
  }

  async function refreshRagStatus() {
    try {
      const st = await apiFetch("/api/rag/status");
      els.ragStatusText.textContent =
        `Índice: ${st.fts_indexed}/${st.total_confirmadas} FTS5 · ` +
        `${st.embeddings_indexed}/${st.total_confirmadas} Embeddings (${st.embedding_model})`;
    } catch (err) {
      els.ragStatusText.textContent = `No se pudo leer estado RAG: ${err.message}`;
    }
  }

  function renderRagResults(data) {
    els.ragResultsMeta.textContent =
      `${data.total_results} resultado(s) · Modo usado: ${data.mode_used}` +
      (data.fts_query ? ` · Tokens FTS5: ${data.fts_query}` : "");
    els.ragResultsList.replaceChildren();

    if (!data.results || data.results.length === 0) {
      els.ragResultsList.appendChild(
        createEl("div", "empty-state", "No se encontraron bitácoras confirmadas similares.")
      );
      return;
    }

    data.results.forEach((r) => {
      const card = createEl("article", "rag-card");
      const top = createEl("div", "rag-card-top");
      top.appendChild(createEl("strong", null, `#${r.bitacora_id} · ${r.titulo}`));
      top.appendChild(createEl("span", "chip", r.asesor));
      card.appendChild(top);

      card.appendChild(
        createEl("div", "muted", `${r.sistema_nombre} · ${r.cliente_nombre} · ${r.fecha_servicio}`)
      );

      const badges = createEl("div", "rag-badges");
      badges.appendChild(createEl("span", "rag-badge", `Origen: ${r.matched_by}`));
      badges.appendChild(createEl("span", "rag-badge", `RRF: ${r.rrf_score}`));
      if (r.fts_rank !== null) {
        badges.appendChild(createEl("span", "rag-badge", `FTS5 #${r.fts_rank}`));
      }
      if (r.semantic_rank !== null) {
        badges.appendChild(
          createEl("span", "rag-badge", `Semántico #${r.semantic_rank} (${r.semantic_similarity})`)
        );
      }
      card.appendChild(badges);

      const prob = createEl("div", "rag-section");
      prob.appendChild(createEl("strong", null, "Problema: "));
      prob.appendChild(document.createTextNode(r.problema_reportado));
      card.appendChild(prob);

      const sol = createEl("div", "rag-section");
      sol.appendChild(createEl("strong", null, "Solución: "));
      sol.appendChild(document.createTextNode(r.solucion_aplicada));
      card.appendChild(sol);

      els.ragResultsList.appendChild(card);
    });
  }

  function renderDraft(draft) {
    state.currentDraft = draft;
    if (!draft) {
      els.draftStatusChip.textContent = "Sin borrador";
      els.draftEmpty.classList.remove("hidden");
      els.draftForm.classList.add("hidden");
      return;
    }

    els.draftStatusChip.textContent = `Borrador #${draft.id}`;
    els.draftEmpty.classList.add("hidden");
    els.draftForm.classList.remove("hidden");

    els.draftId.value = String(draft.id);
    els.draftCliente.value = draft.cliente_nombre;
    els.draftHoras.value = String(draft.duracion_horas);
    els.draftSistema.value = String(draft.sistema_id);
    els.draftFecha.value = draft.fecha_servicio;
    els.draftTitulo.value = draft.titulo;
    els.draftProblema.value = draft.problema_reportado;
    els.draftDiagnostico.value = draft.diagnostico;
    els.draftSolucion.value = draft.solucion_aplicada;

    if (draft.impacto_poliza) {
      const imp = draft.impacto_poliza;
      els.impactContable.textContent = `${imp.saldo_contable_antes}h → ${imp.saldo_contable_despues}h`;
      els.impactProyectado.textContent = `${imp.saldo_proyectado_antes}h → ${imp.saldo_proyectado_despues}h`;
      els.impactNote.textContent = imp.cierra_servicio_pendiente
        ? `Cierra servicio pendiente (libera ${imp.horas_liberadas_pendiente}h comprometidas). Nuevo estado: ${imp.semaforo_despues}.`
        : `Descuento nuevo de ${imp.horas_a_descontar}h. Nuevo estado: ${imp.semaforo_despues}.`;
    }
  }

  function renderHistory() {
    if (!state.dashboard) return;
    els.historyList.replaceChildren();
    state.dashboard.confirmadas.slice(0, 6).forEach((b) => {
      const item = createEl("div", "history-item");
      item.appendChild(createEl("strong", null, `${b.cliente_nombre} (${b.duracion_horas}h)`));
      item.appendChild(createEl("div", null, `${b.sistema_nombre} · ${b.titulo}`));
      item.appendChild(createEl("div", "muted", `${b.asesor} · ${b.fecha_servicio}`));
      els.historyList.appendChild(item);
    });
  }

  function appendChatMessage(role, text, meta = null) {
    const bubble = createEl("article", `msg msg-${role}`);
    bubble.appendChild(createEl("div", null, text));

    if (meta) {
      bubble.appendChild(
        createEl(
          "div",
          "msg-meta",
          `${meta.provider} · ${meta.model} · ${(meta.latency_ms / 1000).toFixed(1)}s`
        )
      );

      if (meta.tool_traces && meta.tool_traces.length > 0) {
        const det = createEl("details", "msg-details");
        det.appendChild(createEl("summary", null, `Herramientas ejecutadas (${meta.tool_traces.length})`));
        meta.tool_traces.forEach((tr) => {
          det.appendChild(
            createEl("div", "trace-item", `• ${tr.tool}(${JSON.stringify(tr.arguments)}) → ${tr.summary} [${tr.duration_ms}ms]`)
          );
        });
        bubble.appendChild(det);
      }

      if (meta.thinking) {
        const detThink = createEl("details", "msg-details");
        detThink.appendChild(createEl("summary", null, "Ver razonamiento interno del modelo"));
        detThink.appendChild(createEl("div", "trace-item", meta.thinking));
        bubble.appendChild(detThink);
      }
    }

    els.chatFeed.appendChild(bubble);
    els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
  }

  function renderModelPill() {
    if (!state.llmConfig) return;
    els.activeModelLabel.textContent = `${state.llmConfig.provider} · ${state.llmConfig.model}`;
  }

  function syncLlmDialogFields() {
    if (!state.llmConfig) return;
    const provider = els.llmProvider.value;
    const info = state.llmConfig.providers[provider];

    els.providerNotes.textContent = info ? info.notes : "";
    els.fieldOllamaUrl.classList.toggle("hidden", provider !== "ollama");
    els.fieldCustomUrl.classList.toggle("hidden", provider !== "custom");
    els.fieldApiKey.classList.toggle("hidden", !(info && info.requires_api_key) && provider !== "custom");

    if (info && info.requires_api_key) {
      els.apiKeyStatus.textContent = info.has_api_key ? "(ya configurada en memoria/.env)" : "(pendiente)";
    } else {
      els.apiKeyStatus.textContent = "";
    }

    els.llmModelSelect.replaceChildren();
    const models = info ? info.models : [];
    if (models.length === 0) {
      els.llmModelSelect.appendChild(createEl("option", null, "Escribe el nombre del modelo abajo"));
    } else {
      models.forEach((m) => {
        els.llmModelSelect.appendChild(createEl("option", null, m));
      });
      if (models.includes(state.llmConfig.model)) {
        els.llmModelSelect.value = state.llmConfig.model;
      }
      if (!els.llmModelInput.value || els.llmProvider.value !== state.llmConfig.provider) {
        els.llmModelInput.value = models[0];
      }
    }
  }

  async function refreshDashboard() {
    state.dashboard = await apiFetch("/api/dashboard");
    renderClients();
    renderSystemOptions();
    renderHistory();

    if (state.currentDraft) {
      const stillOpen = state.dashboard.borradores.find((b) => b.id === state.currentDraft.id);
      renderDraft(stillOpen || null);
    } else if (state.dashboard.borradores.length > 0) {
      renderDraft(state.dashboard.borradores[0]);
    }
  }

  async function refreshLlmConfig() {
    state.llmConfig = await apiFetch("/api/llm/config");
    renderModelPill();
  }

  // Event listeners
  document.querySelectorAll(".prompt-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      els.chatInput.value = btn.dataset.prompt || "";
      els.chatInput.focus();
    });
  });

  els.chatForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = els.chatInput.value.trim();
    if (!text || state.busy) return;

    state.busy = true;
    els.btnSendChat.disabled = true;
    appendChatMessage("user", text);
    els.chatInput.value = "";

    try {
      const res = await apiFetch("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          session_id: SESSION_ID,
          message: text,
          asesor: els.asesorSelect.value,
        }),
      });
      appendChatMessage("assistant", res.reply, res);
      if (res.pending_draft) {
        renderDraft(res.pending_draft);
        switchRightTab("confirm");
        showToast(`Borrador #${res.pending_draft.id} listo para revisar y confirmar.`);
      }
      await refreshDashboard();
    } catch (err) {
      appendChatMessage("assistant", `Error: ${err.message}`);
    } finally {
      state.busy = false;
      els.btnSendChat.disabled = false;
    }
  });

  els.btnResetChat.addEventListener("click", async () => {
    await apiFetch("/api/chat/reset", {
      method: "POST",
      body: JSON.stringify({ session_id: SESSION_ID }),
    });
    els.chatFeed.replaceChildren();
    appendChatMessage("assistant", "Conversación reiniciada. ¿Qué servicio terminaste o qué póliza quieres revisar?");
  });

  els.btnResetDemo.addEventListener("click", async () => {
    await apiFetch("/api/demo/reset", { method: "POST" });
    renderDraft(null);
    els.chatFeed.replaceChildren();
    appendChatMessage("assistant", "Base de datos de demostración restaurada a su estado inicial.");
    await Promise.all([refreshDashboard(), refreshRagStatus()]);
    showToast("Demo reiniciada.");
  });

  function readDraftPayload() {
    return {
      duracion_horas: parseFloat(els.draftHoras.value),
      sistema_id: parseInt(els.draftSistema.value, 10),
      fecha_servicio: els.draftFecha.value,
      titulo: els.draftTitulo.value.trim(),
      problema_reportado: els.draftProblema.value.trim(),
      diagnostico: els.draftDiagnostico.value.trim(),
      solucion_aplicada: els.draftSolucion.value.trim(),
    };
  }

  els.btnSaveDraft.addEventListener("click", async () => {
    if (!state.currentDraft || !els.draftForm.reportValidity()) return;
    try {
      const updated = await apiFetch(`/api/bitacoras/${state.currentDraft.id}`, {
        method: "PATCH",
        body: JSON.stringify(readDraftPayload()),
      });
      renderDraft(updated);
      showToast("Borrador actualizado e impacto recalculado.");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.draftForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!state.currentDraft || !els.draftForm.reportValidity()) return;
    els.btnConfirmDraft.disabled = true;
    try {
      await apiFetch(`/api/bitacoras/${state.currentDraft.id}`, {
        method: "PATCH",
        body: JSON.stringify(readDraftPayload()),
      });
      const res = await apiFetch(`/api/bitacoras/${state.currentDraft.id}/confirmar`, {
        method: "POST",
      });
      renderDraft(null);
      await Promise.all([refreshDashboard(), refreshRagStatus()]);
      showToast(
        `Bitácora #${res.bitacora.id} confirmada e indexada en RAG. Nuevo saldo contable: ${res.estado_poliza.saldo_contable}h.`
      );
      appendChatMessage(
        "assistant",
        `Confirmada la bitácora #${res.bitacora.id} de ${res.estado_poliza.cliente_nombre}. Saldo contable actual: ${res.estado_poliza.saldo_contable}h | Proyectado: ${res.estado_poliza.saldo_proyectado}h (${res.estado_poliza.semaforo}).`
      );
    } catch (err) {
      showToast(err.message);
    } finally {
      els.btnConfirmDraft.disabled = false;
    }
  });

  els.btnDiscardDraft.addEventListener("click", async () => {
    if (!state.currentDraft) return;
    try {
      await apiFetch(`/api/bitacoras/${state.currentDraft.id}/descartar`, { method: "POST" });
      renderDraft(null);
      await refreshDashboard();
      showToast("Borrador descartado sin modificar horas.");
    } catch (err) {
      showToast(err.message);
    }
  });

  // Modal LLM
  els.btnOpenLlmModal.addEventListener("click", async () => {
    await refreshLlmConfig();
    els.llmProvider.value = state.llmConfig.provider;
    els.llmModelInput.value = state.llmConfig.model;
    els.llmOllamaUrl.value = state.llmConfig.ollama_base_url;
    els.llmCustomUrl.value = state.llmConfig.custom_base_url || "";
    els.llmApiKey.value = "";
    els.llmTestResult.classList.add("hidden");
    syncLlmDialogFields();
    els.llmDialog.showModal();
  });

  els.btnCloseLlmModal.addEventListener("click", () => els.llmDialog.close());

  els.llmProvider.addEventListener("change", syncLlmDialogFields);
  els.llmModelSelect.addEventListener("change", () => {
    if (els.llmModelSelect.value && !els.llmModelSelect.value.startsWith("Escribe ")) {
      els.llmModelInput.value = els.llmModelSelect.value;
    }
  });

  async function saveLlmConfigFromForm() {
    const payload = {
      provider: els.llmProvider.value,
      model: els.llmModelInput.value.trim(),
      ollama_base_url: els.llmOllamaUrl.value.trim() || null,
      custom_base_url: els.llmCustomUrl.value.trim() || null,
      api_key: els.llmApiKey.value.trim() || null,
      persist_to_env: els.llmPersist.checked,
    };
    state.llmConfig = await apiFetch("/api/llm/config", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    renderModelPill();
  }

  els.btnTestLlm.addEventListener("click", async () => {
    if (!els.llmForm.reportValidity()) return;
    els.btnTestLlm.disabled = true;
    els.llmTestResult.classList.remove("hidden");
    els.llmTestResult.textContent = "Probando conexión con el modelo...";
    try {
      await saveLlmConfigFromForm();
      const res = await apiFetch("/api/llm/test", { method: "POST" });
      if (res.ok) {
        els.llmTestResult.textContent = `Conexión OK (${res.latency_ms} ms): "${res.reply_preview}"`;
      } else {
        els.llmTestResult.textContent = `Error: ${res.error}`;
      }
    } catch (err) {
      els.llmTestResult.textContent = `Error: ${err.message}`;
    } finally {
      els.btnTestLlm.disabled = false;
    }
  });

  els.llmForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!els.llmForm.reportValidity()) return;
    try {
      await saveLlmConfigFromForm();
      els.llmDialog.close();
      showToast(`Modelo activo: ${state.llmConfig.provider} · ${state.llmConfig.model}`);
    } catch (err) {
      showToast(err.message);
    }
  });

  els.tabBtnConfirm.addEventListener("click", () => switchRightTab("confirm"));
  els.tabBtnRag.addEventListener("click", () => {
    switchRightTab("rag");
    refreshRagStatus();
  });

  els.btnRagReindex.addEventListener("click", async () => {
    els.btnRagReindex.disabled = true;
    try {
      const info = await apiFetch("/api/rag/reindex", { method: "POST" });
      await refreshRagStatus();
      showToast(
        `RAG reindexado: ${info.fts_indexed} FTS5, ${info.embeddings_indexed} embeddings.`
      );
    } catch (err) {
      showToast(err.message);
    } finally {
      els.btnRagReindex.disabled = false;
    }
  });

  els.ragSearchForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!els.ragSearchForm.reportValidity()) return;
    els.btnRagSearch.disabled = true;
    try {
      const res = await apiFetch("/api/rag/search", {
        method: "POST",
        body: JSON.stringify({
          query: els.ragQuery.value.trim(),
          mode: els.ragMode.value,
          sistema_nombre: els.ragSistema.value || null,
          limit: 5,
        }),
      });
      renderRagResults(res);
    } catch (err) {
      showToast(err.message);
    } finally {
      els.btnRagSearch.disabled = false;
    }
  });

  // Voz (Fase 3 - faster-whisper)
  async function refreshAudioStatus() {
    try {
      const st = await apiFetch("/api/audio/status");
      if (!st.available) {
        els.voiceStatus.textContent = "Whisper no disponible en backend";
        els.btnRecordAudio.disabled = true;
        els.btnUploadAudio.disabled = true;
      } else {
        els.voiceStatus.textContent = `Whisper ${st.model} (${st.language}) · ${st.loaded ? "cargado" : "listo"}`;
      }
    } catch (err) {
      els.voiceStatus.textContent = "Estado de voz no disponible";
    }
  }

  function formatSeconds(sec) {
    const mm = String(Math.floor(sec / 60)).padStart(2, "0");
    const ss = String(sec % 60).padStart(2, "0");
    return `${mm}:${ss}`;
  }

  function pickRecorderMime() {
    if (typeof MediaRecorder === "undefined" || !MediaRecorder.isTypeSupported) return "";
    const candidates = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    return candidates.find((m) => MediaRecorder.isTypeSupported(m)) || "";
  }

  async function sendAudioForTranscription(blobOrFile, filename) {
    const formData = new FormData();
    formData.append("file", blobOrFile, filename);
    els.btnRecordAudio.disabled = true;
    els.btnUploadAudio.disabled = true;
    els.voiceStatus.textContent = "Transcribiendo audio con Whisper local...";

    try {
      const resp = await fetch("/api/audio/transcribe", {
        method: "POST",
        body: formData,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Error HTTP ${resp.status}`);
      }
      if (!data.text) {
        els.voiceStatus.textContent = "No se detectó voz clara en el audio.";
        showToast("No se detectó texto en el audio.");
        return;
      }

      const prev = els.chatInput.value.trim();
      els.chatInput.value = prev ? `${prev} ${data.text}` : data.text;
      els.voiceStatus.textContent =
        `Transcrito (${data.duration_seconds}s audio en ${(data.latency_ms / 1000).toFixed(1)}s · ${data.model})`;
      showToast("Audio transcrito correctamente.");

      if (els.voiceAutoSend.checked && !state.busy) {
        els.chatForm.requestSubmit();
      } else {
        els.chatInput.focus();
      }
    } catch (err) {
      els.voiceStatus.textContent = `Error al transcribir: ${err.message}`;
      showToast(err.message);
    } finally {
      els.btnRecordAudio.disabled = false;
      els.btnUploadAudio.disabled = false;
    }
  }

  function stopMicStream() {
    if (mediaStream) {
      mediaStream.getTracks().forEach((t) => t.stop());
      mediaStream = null;
    }
  }

  els.btnRecordAudio.addEventListener("click", async () => {
    if (mediaRecorder && mediaRecorder.state === "recording") {
      mediaRecorder.stop();
      return;
    }

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showToast("Este navegador no soporta grabación de micrófono; usa 'Subir audio'.");
      return;
    }

    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = pickRecorderMime();
      mediaRecorder = mimeType
        ? new MediaRecorder(mediaStream, { mimeType })
        : new MediaRecorder(mediaStream);
      audioChunks = [];
      recordSeconds = 0;

      mediaRecorder.addEventListener("dataavailable", (e) => {
        if (e.data && e.data.size > 0) audioChunks.push(e.data);
      });

      mediaRecorder.addEventListener("stop", async () => {
        clearInterval(recordTimer);
        els.btnRecordAudio.classList.remove("btn-recording");
        els.btnRecordAudio.setAttribute("aria-pressed", "false");
        els.btnRecordAudio.textContent = "Grabar voz";
        const usedMime = mediaRecorder.mimeType || "audio/webm";
        const ext = usedMime.includes("mp4") ? "m4a" : usedMime.includes("ogg") ? "ogg" : "webm";
        const blob = new Blob(audioChunks, { type: usedMime });
        stopMicStream();
        await sendAudioForTranscription(blob, `nota_voz.${ext}`);
      });

      mediaRecorder.start(250);
      els.btnRecordAudio.classList.add("btn-recording");
      els.btnRecordAudio.setAttribute("aria-pressed", "true");
      els.btnRecordAudio.textContent = `Detener ${formatSeconds(0)}`;
      els.voiceStatus.textContent = "Grabando nota de voz...";

      recordTimer = setInterval(() => {
        recordSeconds += 1;
        els.btnRecordAudio.textContent = `Detener ${formatSeconds(recordSeconds)}`;
      }, 1000);
    } catch (err) {
      stopMicStream();
      showToast(`No se pudo acceder al micrófono: ${err.message}`);
      els.voiceStatus.textContent = "Permiso de micrófono denegado o no disponible";
    }
  });

  els.btnUploadAudio.addEventListener("click", () => {
    els.audioFileInput.value = "";
    els.audioFileInput.click();
  });

  els.audioFileInput.addEventListener("change", async () => {
    const file = els.audioFileInput.files && els.audioFileInput.files[0];
    if (!file) return;
    await sendAudioForTranscription(file, file.name);
  });

  // Init
  (async function init() {
    await Promise.all([
      refreshDashboard(),
      refreshLlmConfig(),
      refreshRagStatus(),
      refreshAudioStatus(),
    ]);
    appendChatMessage(
      "assistant",
      "Hola. Estoy conectado al backend de pólizas, al índice RAG híbrido y al motor local de voz Whisper. Puedes consultar saldos, buscar incidencias pasadas o dictar/subir una nota de voz de un soporte terminado."
    );
  })();
})();
