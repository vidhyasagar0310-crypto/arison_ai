from __future__ import annotations
import gc
import io
import wave
from pathlib import Path
from typing import Any
from app.voice.stt_whisper import VoiceServiceError


class LocalPiperTTS:
    def __init__(self, voice_model_path: Path) -> None:
        self._model_path = voice_model_path
        self._voice: Any | None = None

    @property
    def is_loaded(self) -> bool:
        return self._voice is not None

    def load(self) -> None:
        if self._voice is not None:
            return
        if not self._model_path.exists():
            raise VoiceServiceError(f"Piper ONNX model not found at {self._model_path}")
        try:
            from piper import PiperVoice
        except ImportError as exc:
            raise VoiceServiceError("piper-tts is not installed. Run: pip install piper-tts") from exc
        self._voice = PiperVoice.load(str(self._model_path))

    def unload(self) -> None:
        self._voice = None
        gc.collect()

    def synthesize_wav(self, text: str) -> bytes:
        if not text.strip():
            raise VoiceServiceError("Cannot synthesize empty text")
        if self._voice is None:
            self.load()
        buffer = io.BytesIO()
        try:
            with wave.open(buffer, "wb") as wav_file:
                self._voice.synthesize(text.strip(), wav_file)
            return buffer.getvalue()
        except Exception as exc:
            raise VoiceServiceError(f"TTS synthesis failed: {exc}") from exc
