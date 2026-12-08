import React, { useRef, useState } from "react";
import type { VoiceState } from "../../types/chat";

interface VoiceControlsProps {
  apiBaseUrl?: string;
  voiceState: VoiceState;
  autoSpeak: boolean;
  onVoiceStateChange: (s: VoiceState) => void;
  onToggleAutoSpeak: () => void;
  onStopAudio: () => void;
  onTranscript: (text: string) => void;
}

export const VoiceControls: React.FC<VoiceControlsProps> = ({
  apiBaseUrl = "",
  voiceState,
  autoSpeak,
  onVoiceStateChange,
  onToggleAutoSpeak,
  onStopAudio,
  onTranscript,
}) => {
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  const handleToggleVoice = async () => {
    setBusy(true);
    const next = !voiceEnabled;
    try {
      const res = await fetch(`${apiBaseUrl}/api/voice/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: next }),
      });
      if (res.ok) setVoiceEnabled(next);
    } finally {
      setBusy(false);
    }
  };

  const handleMicClick = async () => {
    if (!voiceEnabled) return;
    if (voiceState === "listening" && recorderRef.current) {
      recorderRef.current.stop();
      onVoiceStateChange("thinking");
      return;
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream);
    chunksRef.current = [];
    recorder.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const form = new FormData();
      form.append("audio", new Blob(chunksRef.current, { type: "audio/webm" }), "voice.webm");
      setBusy(true);
      try {
        const res = await fetch(`${apiBaseUrl}/api/voice/stt`, { method: "POST", body: form });
        if (res.ok) {
          const data = await res.json();
          if (data.text) onTranscript(data.text);
        }
      } finally {
        setBusy(false);
        onVoiceStateChange("idle");
      }
    };
    recorderRef.current = recorder;
    recorder.start();
    onVoiceStateChange("listening");
  };

  const hudLabel: Record<VoiceState, string> = {
    idle: "Idle",
    listening: "Listening...",
    thinking: "Thinking...",
    speaking: "Speaking...",
  };

  const isActive = voiceState !== "idle";

  return (
    <div className="flex items-center gap-1.5">
      <button
        type="button"
        disabled={busy}
        onClick={() => void handleToggleVoice()}
        className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
          voiceEnabled ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300" : "border-slate-700 bg-slate-900 text-slate-300 hover:text-white"
        }`}
      >
        <span className={`h-2 w-2 rounded-full ${isActive ? "bg-indigo-400 animate-ping" : voiceEnabled ? "bg-emerald-400" : "bg-slate-600"}`} />
        <span>{voiceEnabled ? hudLabel[voiceState] : "Voice"}</span>
      </button>

      {voiceEnabled && (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleMicClick()}
            className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
              voiceState === "listening" ? "bg-rose-600 text-white animate-pulse" : "bg-indigo-600 text-white hover:bg-indigo-500"
            }`}
          >
            {voiceState === "listening" ? "Stop Mic" : "Mic"}
          </button>

          <button
            type="button"
            onClick={onToggleAutoSpeak}
            title="Auto-speak Arison replies via local Piper TTS"
            className={`rounded-lg border px-2 py-1.5 text-xs font-medium transition ${
              autoSpeak ? "border-sky-500/50 bg-sky-500/15 text-sky-200" : "border-slate-700 bg-slate-900 text-slate-400"
            }`}
          >
            Auto-Speak
          </button>

          {voiceState === "speaking" && (
            <button
              type="button"
              onClick={onStopAudio}
              className="rounded-lg border border-rose-500/50 bg-rose-500/20 px-2 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/30"
            >
              Stop Audio
            </button>
          )}
        </>
      )}
    </div>
  );
};
