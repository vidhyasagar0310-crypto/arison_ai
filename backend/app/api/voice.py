from __future__ import annotations
from pathlib import Path
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from app.voice.stt_whisper import VoiceServiceError

router = APIRouter(prefix="/api/voice", tags=["voice"])


class VoiceToggleRequest(BaseModel):
    enabled: bool


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/toggle")
async def toggle_voice(request: Request, body: VoiceToggleRequest) -> dict[str, bool]:
    stt = request.app.state.stt
    tts = request.app.state.tts
    try:
        if body.enabled:
            stt.load()
            if Path(tts._model_path).exists():
                tts.load()
        else:
            stt.unload()
            tts.unload()
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"enabled": body.enabled, "stt_loaded": stt.is_loaded, "tts_loaded": tts.is_loaded}


@router.post("/stt")
async def speech_to_text(request: Request, audio: UploadFile = File(...)) -> dict[str, str]:
    raw_audio = await audio.read()
    suffix = Path(audio.filename or "clip.webm").suffix or ".webm"
    try:
        transcript = request.app.state.stt.transcribe_bytes(raw_audio, suffix=suffix)
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"text": transcript}


@router.post("/tts")
async def text_to_speech(request: Request, body: TtsRequest) -> Response:
    try:
        wav_bytes = request.app.state.tts.synthesize_wav(body.text)
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=wav_bytes, media_type="audio/wav")
