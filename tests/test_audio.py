"""Tests de Fase 3: transcripción de voz local, domain prompt y endpoints /api/audio."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from app.agent.providers import RuntimeLLMConfig
from app.db.database import db_session
from app.db.seed import seed_db
from app.main import create_app
from app.services.audio import WhisperTranscriber, build_domain_prompt


class FakeWhisperModel:
    def transcribe(self, audio_input, **kwargs):
        assert isinstance(audio_input, np.ndarray)
        seg = SimpleNamespace(
            text="Acabo de terminar con Clínica Dental Reforma en ERP Inventarios Pro por una hora."
        )
        info = SimpleNamespace(language="es", language_probability=0.985, duration=4.8)
        return [seg], info


def test_build_domain_prompt_incluye_sistemas_y_clientes(tmp_path: Path) -> None:
    db_file = tmp_path / "audio_prompt.db"
    seed_db(db_file, force=True)
    with db_session(db_file) as conn:
        prompt = build_domain_prompt(conn)
        assert "CONTPAQi Nóminas" in prompt
        assert "ERP Inventarios Pro" in prompt
        assert "Clínica Dental Reforma" in prompt
        assert "CFDI 4.0" in prompt


def test_endpoints_audio_status_y_transcribe(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.audio._decode_audio_16k_mono",
        lambda path: np.zeros(1600, dtype=np.float32),
    )
    db_file = tmp_path / "audio_api.db"
    env_file = tmp_path / ".env"
    rc = RuntimeLLMConfig(
        provider="ollama",
        model="qwen3.5:9b",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_native_url="http://127.0.0.1:11434",
    )
    transcriber = WhisperTranscriber(model_name="small", device="cpu", max_upload_mb=1)
    transcriber._model = FakeWhisperModel()

    app = create_app(
        db_path=db_file,
        runtime_config=rc,
        env_path=env_file,
        transcriber=transcriber,
    )

    with TestClient(app) as client:
        st = client.get("/api/audio/status")
        assert st.status_code == 200
        st_json = st.json()
        assert st_json["available"] is True
        assert st_json["loaded"] is True
        assert st_json["model"] == "small"

        # Audio válido (.ogg)
        res = client.post(
            "/api/audio/transcribe",
            files={"file": ("nota_whatsapp.ogg", b"OggS-fake-audio-bytes", "audio/ogg")},
        )
        assert res.status_code == 200
        body = res.json()
        assert "Clínica Dental Reforma" in body["text"]
        assert body["language"] == "es"
        assert body["duration_seconds"] == 4.8
        assert body["domain_prompt_used"] is True

        # Archivo vacío -> 400
        empty_res = client.post(
            "/api/audio/transcribe",
            files={"file": ("vacio.ogg", b"", "audio/ogg")},
        )
        assert empty_res.status_code == 400

        # Formato no soportado -> 400
        bad_res = client.post(
            "/api/audio/transcribe",
            files={"file": ("notas.txt", b"hola", "text/plain")},
        )
        assert bad_res.status_code == 400

        # Exceso de tamaño (> 1 MB) -> 413
        big_res = client.post(
            "/api/audio/transcribe",
            files={"file": ("largo.ogg", b"0" * (1024 * 1024 + 10), "audio/ogg")},
        )
        assert big_res.status_code == 413


def test_fallback_a_cpu_si_falla_cuda(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.audio._decode_audio_16k_mono",
        lambda path: np.zeros(1600, dtype=np.float32),
    )

    class FailingCudaModel:
        def transcribe(self, audio_input, **kwargs):
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")

    class FakeWhisperModelFactory:
        def __init__(self, model_name, device="auto", compute_type="int8"):
            self.device = device
            self.compute_type = compute_type

        def transcribe(self, audio_input, **kwargs):
            if self.device == "cuda":
                raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
            return FakeWhisperModel().transcribe(audio_input, **kwargs)

    import faster_whisper

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModelFactory)

    transcriber = WhisperTranscriber(model_name="small", device="cuda", compute_type="float16")
    transcriber._model = FailingCudaModel()

    result = transcriber.transcribe_bytes(
        b"OggS-fake-audio-bytes",
        filename="nota_whatsapp.ogg",
        content_type="audio/ogg",
    )

    assert "Clínica Dental Reforma" in result["text"]
    assert result["device"] == "cpu"
    assert transcriber.status()["device"] == "cpu"
    assert transcriber.status()["compute_type"] == "int8"
