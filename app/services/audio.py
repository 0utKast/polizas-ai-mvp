"""Transcripción local de voz a texto con faster-whisper y vocabulario de dominio."""

from __future__ import annotations

import logging
import os
import shutil
import site
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)
_WINDOWS_DLL_HANDLES: list[Any] = []
_CUDA_DLLS_REGISTERED = False

_CUDA_ERROR_MARKERS = (
    "cublas",
    "cudnn",
    "cuda",
    "nvrtc",
    "curand",
    "cufft",
    "no kernel image",
)


def _register_windows_cuda_dlls() -> list[Path]:
    """Registra carpetas nvidia/*/bin de site-packages en Windows antes de cargar CTranslate2."""
    global _CUDA_DLLS_REGISTERED
    if sys.platform != "win32" or _CUDA_DLLS_REGISTERED:
        return []

    roots: list[Path] = [Path(sys.prefix) / "Lib" / "site-packages"]
    try:
        for sp in site.getsitepackages():
            p = Path(sp)
            if p not in roots:
                roots.append(p)
    except Exception:
        pass

    registered: list[Path] = []
    current_path = os.environ.get("PATH", "")
    path_parts = current_path.split(os.pathsep) if current_path else []

    for root in roots:
        nvidia_dir = root / "nvidia"
        if not nvidia_dir.is_dir():
            continue
        for bin_dir in sorted(nvidia_dir.glob("*/bin")):
            if not bin_dir.is_dir():
                continue
            bin_str = str(bin_dir)
            if hasattr(os, "add_dll_directory"):
                try:
                    _WINDOWS_DLL_HANDLES.append(os.add_dll_directory(bin_str))
                except OSError:
                    pass
            if bin_str not in path_parts:
                path_parts.insert(0, bin_str)
            registered.append(bin_dir)

    if registered:
        os.environ["PATH"] = os.pathsep.join(path_parts)
    _CUDA_DLLS_REGISTERED = True
    return registered


def _is_cuda_runtime_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in _CUDA_ERROR_MARKERS)

SUPPORTED_AUDIO_EXTENSIONS = {
    ".webm",
    ".ogg",
    ".opus",
    ".m4a",
    ".mp3",
    ".wav",
    ".mp4",
    ".aac",
    ".flac",
}


class PayloadTooLargeError(ValueError):
    """Se lanza cuando el archivo de audio supera el límite configurado."""


def build_domain_prompt(conn: sqlite3.Connection) -> str:
    """Construye un initial_prompt con sistemas y clientes reales de SQLite."""
    sistemas = [
        r["nombre"]
        for r in conn.execute("SELECT nombre FROM sistemas ORDER BY id ASC").fetchall()
    ]
    clientes = [
        r["nombre"]
        for r in conn.execute(
            "SELECT nombre FROM clientes WHERE activo = 1 ORDER BY id ASC"
        ).fetchall()
    ]
    return (
        "Bitácora de soporte técnico en México. "
        f"Sistemas: {', '.join(sistemas)}. "
        f"Clientes: {', '.join(clientes)}. "
        "Siglas y términos: CFDI 4.0, CSD, SAT, PTU, ISR, REP 2.0, CRP20214, NOM157, SQL Server, SUSPECT, DBCC CHECKDB."
    )


def _infer_suffix(filename: str, content_type: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext in SUPPORTED_AUDIO_EXTENSIONS:
        return ext

    ctype = (content_type or "").split(";")[0].strip().lower()
    mime_map = {
        "audio/webm": ".webm",
        "video/webm": ".webm",
        "audio/ogg": ".ogg",
        "audio/opus": ".opus",
        "audio/mp4": ".m4a",
        "audio/x-m4a": ".m4a",
        "audio/m4a": ".m4a",
        "audio/mpeg": ".mp3",
        "audio/mp3": ".mp3",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
        "audio/wave": ".wav",
        "audio/aac": ".aac",
        "audio/flac": ".flac",
    }
    if ctype in mime_map:
        return mime_map[ctype]
    if ctype.startswith("audio/"):
        return ".webm"

    raise ValueError(
        "Formato de audio no soportado. Usa .webm, .ogg, .opus, .m4a, .mp3, .wav, .aac o .flac."
    )


def _decode_audio_16k_mono(path: Path) -> np.ndarray:
    """Decodifica audio a float32 mono 16kHz sin depender de faster_whisper.decode_audio (av>=19)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        res = subprocess.run(
            [
                ffmpeg_bin,
                "-nostdin",
                "-threads",
                "0",
                "-i",
                str(path),
                "-f",
                "f32le",
                "-acodec",
                "pcm_f32le",
                "-ac",
                "1",
                "-ar",
                "16000",
                "pipe:1",
            ],
            capture_output=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout:
            return np.frombuffer(res.stdout, dtype=np.float32).copy()

    # Fallback con PyAV directo (sin metadata_errors="ignore", incompatible con av>=19)
    import av

    resampler = av.audio.resampler.AudioResampler(
        format="fltp", layout="mono", rate=16000
    )
    chunks: list[np.ndarray] = []
    with av.open(str(path), mode="r") as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("El archivo no contiene una pista de audio válida.")
        for frame in container.decode(stream):
            for out_frame in resampler.resample(frame):
                arr = out_frame.to_ndarray()
                chunks.append(arr[0] if arr.ndim > 1 else arr)
        for out_frame in resampler.resample(None):
            arr = out_frame.to_ndarray()
            chunks.append(arr[0] if arr.ndim > 1 else arr)

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32, copy=False)


class WhisperTranscriber:
    """Wrapper thread-safe con carga perezosa para faster-whisper."""

    def __init__(
        self,
        *,
        model_name: str = "small",
        device: str = "auto",
        compute_type: str = "int8",
        default_language: str = "es",
        max_upload_mb: int = 25,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.default_language = default_language
        self.max_upload_mb = max_upload_mb
        self._model: Any = None
        self._lock = threading.Lock()

    def _is_package_available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401

            return True
        except Exception:
            return False

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                _register_windows_cuda_dlls()
                from faster_whisper import WhisperModel

                try:
                    self._model = WhisperModel(
                        self.model_name,
                        device=self.device,
                        compute_type=self.compute_type,
                    )
                except Exception as exc:
                    if self.device != "cpu" and _is_cuda_runtime_error(exc):
                        logger.warning(
                            "CUDA unavailable for faster-whisper (%s); falling back to cpu/int8.",
                            exc,
                        )
                        self.device = "cpu"
                        self.compute_type = "int8"
                        self._model = WhisperModel(
                            self.model_name,
                            device="cpu",
                            compute_type="int8",
                        )
                    else:
                        raise
        return self._model

    def _fallback_to_cpu(self, exc: Exception) -> Any:
        logger.warning(
            "CUDA inference failed for faster-whisper (%s); falling back to cpu/int8.",
            exc,
        )
        with self._lock:
            from faster_whisper import WhisperModel

            self.device = "cpu"
            self.compute_type = "int8"
            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type="int8",
            )
            return self._model

    def _run_transcribe(
        self, model: Any, audio_input: np.ndarray, kwargs: dict[str, Any]
    ) -> tuple[list[str], Any]:
        run_kwargs = dict(kwargs)
        try:
            segments, info = model.transcribe(audio_input, **run_kwargs)
            return [seg.text.strip() for seg in segments if seg.text.strip()], info
        except Exception as exc:
            if self.device != "cpu" and _is_cuda_runtime_error(exc):
                raise
            # Fallback sin VAD si algún entorno/audio falla en el filtro Silero VAD
            run_kwargs["vad_filter"] = False
            segments, info = model.transcribe(audio_input, **run_kwargs)
            return [seg.text.strip() for seg in segments if seg.text.strip()], info

    def status(self) -> dict[str, Any]:
        """Estado actual del motor de transcripción local."""
        return {
            "available": self._is_package_available(),
            "loaded": self._model is not None,
            "model": self.model_name,
            "device": self.device,
            "compute_type": self.compute_type,
            "language": self.default_language,
            "max_upload_mb": self.max_upload_mb,
        }

    def transcribe_bytes(
        self,
        data: bytes,
        *,
        filename: str,
        content_type: str | None = None,
        language: str | None = None,
        initial_prompt: str | None = None,
    ) -> dict[str, Any]:
        """Transcribe bytes de audio a texto limpiando siempre archivos temporales."""
        if not data:
            raise ValueError("El archivo de audio está vacío.")

        max_bytes = self.max_upload_mb * 1024 * 1024
        if len(data) > max_bytes:
            raise PayloadTooLargeError(
                f"El audio excede el límite de {self.max_upload_mb} MB."
            )

        suffix = _infer_suffix(filename, content_type)
        lang = (language or self.default_language or "es").strip() or "es"

        t0 = time.perf_counter()
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)

            model = self._get_model()
            audio_input = _decode_audio_16k_mono(tmp_path)
            kwargs: dict[str, Any] = {
                "language": lang,
                "beam_size": 5,
                "vad_filter": True,
            }
            if initial_prompt:
                kwargs["initial_prompt"] = initial_prompt

            try:
                text_parts, info = self._run_transcribe(model, audio_input, kwargs)
            except Exception as exc:
                if self.device != "cpu" and _is_cuda_runtime_error(exc):
                    model = self._fallback_to_cpu(exc)
                    text_parts, info = self._run_transcribe(model, audio_input, kwargs)
                else:
                    raise

            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            transcript = " ".join(text_parts).strip()

            return {
                "text": transcript,
                "language": getattr(info, "language", lang),
                "language_probability": round(
                    float(getattr(info, "language_probability", 1.0)), 4
                ),
                "duration_seconds": round(float(getattr(info, "duration", 0.0)), 2),
                "latency_ms": elapsed_ms,
                "model": self.model_name,
                "device": self.device,
                "domain_prompt_used": bool(initial_prompt),
            }
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
