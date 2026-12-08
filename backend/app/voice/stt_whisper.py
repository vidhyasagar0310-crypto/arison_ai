from __future__ import annotations

import gc
import tempfile
from pathlib import Path
from typing import Any


class VoiceServiceError(RuntimeError):
    """Raised when local STT or TTS execution fails."""


class LocalWhisperSTT:
    def __init__(self, model_size: str = "tiny", use_cuda: bool = False) -> None:
        self._model_size = model_size
        self._use_cuda = use_cuda
        self._model: Any | None = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self, use_cuda: bool | None = None) -> None:
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise VoiceServiceError("faster-whisper is not installed. Run: pip install faster-whisper") from exc

        cuda = self._use_cuda if use_cuda is None else use_cuda
        device = "cuda" if cuda else "cpu"
        compute_type = "float16" if cuda else "int8"
        self._model = WhisperModel(self._model_size, device=device, compute_type=compute_type)

    def unload(self) -> None:
        self._model = None
        gc.collect()

    def transcribe_bytes(self, audio_bytes: bytes, suffix: str = ".webm") -> str:
        if self._model is None:
            self.load()
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = Path(tmp.name)
        try:
            segments, _info = self._model.transcribe(str(tmp_path), beam_size=1)
            return " ".join(seg.text.strip() for seg in segments).strip()
        except Exception as exc:
            raise VoiceServiceError(f"STT transcription failed: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)
