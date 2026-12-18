"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Lock,
  Mic,
  Play,
  Sparkles,
  Square,
  Volume2,
  X,
} from "lucide-react";
import { roxaApi, WS_BASE } from "@/lib/api";
import type {
  ActiveMode,
  ExtractedVibeDNA,
  OnboardingCompleteResponse,
  Profile,
} from "@/lib/types";

interface VoiceOnboardingModalProps {
  open: boolean;
  onClose: () => void;
  viewerId: string;
  activeMode: ActiveMode;
  onCompleted: (updatedProfile: Profile, dna: ExtractedVibeDNA) => void;
}

interface TurnBubble {
  role: "assistant" | "user";
  text: string;
  audioWavBase64?: string;
  waveform?: number[];
  ttftMs?: number;
  provider?: string;
}

const DEMO_SPOKEN_CLIPS: Record<ActiveMode, string[]> = {
  dating: [
    "My ideal Tuesday night is hitting a dim Mission vinyl listening bar, splitting spicy galbi or rice cakes after, and debating weird sci-fi or A24 movie endings.",
    "Humor is dry deadpan mixed with warm teasing. I way prefer trading a 15-second voice note and grabbing an espresso tonic within two days over endless texting marathons.",
    "I click hard with curious builders, artists, or food nerds who are kind to bartenders and actually follow through. Hard dealbreakers are flakiness and stiff job-interview dinners.",
  ],
  social: [
    "Lately I love pulling a small crew together for Saturday rooftop open decks with vinyl house records, or an evening bouldering session followed by birria tacos.",
    "Keep communication super direct and low-ego — drop a quick voice note with a real time and neighborhood spot, zero flaky 'we should hang sometime' loops.",
    "Looking for music heads, climbers, and creative friends who welcome newcomers and bring good energy without pretentious networking vibes.",
  ],
};

function encodePcm16WavBase64(samples: Float32Array, sampleRate = 16000): string {
  const numSamples = samples.length;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + numSamples * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, numSamples * 2, true);

  let offset = 44;
  for (let i = 0; i < numSamples; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }

  let binary = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

function makeSynthetic16kWavBase64(): string {
  const sr = 16000;
  const samples = new Float32Array(Math.floor(sr * 0.35));
  for (let i = 0; i < samples.length; i++) {
    samples[i] = 0.22 * Math.sin((2 * Math.PI * 293.66 * i) / sr);
  }
  return encodePcm16WavBase64(samples, sr);
}

export function VoiceOnboardingModal({
  open,
  onClose,
  viewerId,
  activeMode,
  onCompleted,
}: VoiceOnboardingModalProps) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<TurnBubble[]>([]);
  const [streamingDraft, setStreamingDraft] = useState<string>("");
  const [turnIndex, setTurnIndex] = useState<number>(0);
  const [readyToComplete, setReadyToComplete] = useState<boolean>(false);

  const [isRecording, setIsRecording] = useState<boolean>(false);
  const [liveCaption, setLiveCaption] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [extracting, setExtracting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Local-first privacy toggles
  const [storeExcerptsConsent, setStoreExcerptsConsent] = useState<boolean>(true);
  const [storeAudioConsent, setStoreAudioConsent] = useState<boolean>(false);

  const [completedResult, setCompletedResult] =
    useState<OnboardingCompleteResponse | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const pcmChunksRef = useRef<Float32Array[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const speechRecRef = useRef<any>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setTurns([]);
    setStreamingDraft("");
    setTurnIndex(0);
    setReadyToComplete(false);
    setCompletedResult(null);
    setError(null);
    setLiveCaption("");

    const wsUrl = `${WS_BASE}/ws/onboarding/interview?user_id=${encodeURIComponent(
      viewerId
    )}&mode=${encodeURIComponent(activeMode)}`;

    try {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onmessage = (evt) => {
        if (cancelled) return;
        try {
          const msg = JSON.parse(evt.data);
          if (msg.type === "token") {
            setStreamingDraft((prev) => prev + String(msg.delta || ""));
          } else if (msg.type === "interviewer_turn") {
            setSessionId(msg.session_id);
            setStreamingDraft("");
            setTurnIndex(Number(msg.turn_index || 0));
            setReadyToComplete(Boolean(msg.ready_to_complete));
            setTurns((prev) => [
              ...prev,
              {
                role: "assistant",
                text: msg.interviewer_text,
                audioWavBase64: msg.audio_wav_base64,
                waveform: msg.waveform,
                ttftMs: msg.ttft_ms,
                provider: msg.provider,
              },
            ]);
            setBusy(false);
          } else if (msg.type === "moderation_blocked") {
            setError(`Roxa Safety Guard blocked turn: ${msg.reason}`);
            setBusy(false);
          } else if (msg.type === "onboarding_complete" && msg.result) {
            const res = msg.result as OnboardingCompleteResponse;
            setCompletedResult(res);
            setExtracting(false);
            onCompleted(res.profile, res.vibe_dna);
          } else if (msg.type === "error") {
            setError(String(msg.detail || "Voice interview error"));
            setBusy(false);
            setExtracting(false);
          }
        } catch {
          // ignore parse error
        }
      };

      ws.onerror = () => {
        // Fallback to REST session start if WS unavailable
        if (!cancelled && turns.length === 0) {
          roxaApi
            .startOnboarding(viewerId, activeMode)
            .then((s) => {
              if (cancelled) return;
              setSessionId(s.session_id);
              setTurns([
                {
                  role: "assistant",
                  text: s.interviewer_text,
                  audioWavBase64: s.audio_wav_base64,
                  waveform: s.waveform,
                },
              ]);
            })
            .catch((e) => {
              if (!cancelled)
                setError(
                  e instanceof Error ? e.message : "Could not start interview"
                );
            });
        }
      };
    } catch {
      // REST fallback handled if WS constructor throws
    }

    return () => {
      cancelled = true;
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, viewerId, activeMode]);

  function playWavBase64(b64?: string) {
    if (!b64) return;
    try {
      const audio = new Audio(`data:audio/wav;base64,${b64}`);
      void audio.play();
    } catch {
      // ignore autoplay block
    }
  }

  async function startMicCapture() {
    setError(null);
    setLiveCaption("");
    pcmChunksRef.current = [];
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const ctx = new AudioContext({ sampleRate: 16000 });
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      proc.onaudioprocess = (e) => {
        const input = e.inputBuffer.getChannelData(0);
        pcmChunksRef.current.push(new Float32Array(input));
      };
      source.connect(proc);
      proc.connect(ctx.destination);

      // Optional browser Web Speech live captioning alongside 16 kHz PCM capture
      const w = window as unknown as Record<string, unknown>;
      const SpeechRec = (w.SpeechRecognition || w.webkitSpeechRecognition) as
        | (new () => {
            continuous: boolean;
            interimResults: boolean;
            lang: string;
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            onresult: ((ev: any) => void) | null;
            start: () => void;
            stop: () => void;
          })
        | undefined;
      if (SpeechRec) {
        const rec = new SpeechRec();
        rec.continuous = true;
        rec.interimResults = true;
        rec.lang = "en-US";
        rec.onresult = (ev) => {
          let txt = "";
          for (let i = 0; i < ev.results.length; i++) {
            txt += ev.results[i][0].transcript + " ";
          }
          setLiveCaption(txt.trim());
        };
        rec.start();
        speechRecRef.current = rec;
      }
      setIsRecording(true);
    } catch {
      setError(
        "Microphone permission unavailable — use a 1-Tap Simulated Voice Clip below to test the 16 kHz WAV pipeline!"
      );
    }
  }

  async function stopMicAndSend() {
    setIsRecording(false);
    if (speechRecRef.current) {
      try {
        speechRecRef.current.stop();
      } catch {
        // ignore
      }
      speechRecRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      try {
        await audioCtxRef.current.close();
      } catch {
        // ignore
      }
      audioCtxRef.current = null;
    }

    const totalLen = pcmChunksRef.current.reduce((acc, c) => acc + c.length, 0);
    const merged = new Float32Array(Math.max(1600, totalLen));
    let offset = 0;
    for (const chunk of pcmChunksRef.current) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }
    const wavB64 = encodePcm16WavBase64(merged, 16000);
    const fallbackClip =
      DEMO_SPOKEN_CLIPS[activeMode][
        Math.min(turnIndex, DEMO_SPOKEN_CLIPS[activeMode].length - 1)
      ];
    await sendSpokenTurn(liveCaption.trim() || fallbackClip, wavB64);
    setLiveCaption("");
  }

  async function sendSpokenTurn(transcriptText: string, wavBase64?: string) {
    if (!transcriptText.trim() || busy) return;
    setError(null);
    setBusy(true);
    const wavPayload = wavBase64 || makeSynthetic16kWavBase64();

    setTurns((prev) => [...prev, { role: "user", text: transcriptText.trim() }]);

    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: "voice_turn",
          audio_wav_base64: wavPayload,
          transcript: transcriptText.trim(),
          store_audio_consent: storeAudioConsent,
          store_excerpts_consent: storeExcerptsConsent,
        })
      );
      return;
    }

    // REST fallback
    if (!sessionId) {
      setBusy(false);
      return;
    }
    try {
      const res = await roxaApi.submitOnboardingTurn(viewerId, {
        session_id: sessionId,
        audio_wav_base64: wavPayload,
        transcript: transcriptText.trim(),
        store_audio_consent: storeAudioConsent,
        store_excerpts_consent: storeExcerptsConsent,
      });
      setTurnIndex(res.turn_index);
      setReadyToComplete(res.ready_to_complete);
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          text: res.interviewer_text,
          audioWavBase64: res.audio_wav_base64,
          waveform: res.waveform,
          ttftMs: res.ttft_ms,
          provider: res.provider,
        },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Voice turn failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleExtractVibeDna() {
    setError(null);
    setExtracting(true);
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: "finalize",
          store_audio_consent: storeAudioConsent,
          store_excerpts_consent: storeExcerptsConsent,
        })
      );
      return;
    }
    if (!sessionId) {
      setExtracting(false);
      return;
    }
    try {
      const res = await roxaApi.completeOnboarding(viewerId, {
        session_id: sessionId,
        store_audio_consent: storeAudioConsent,
        store_excerpts_consent: storeExcerptsConsent,
      });
      setCompletedResult(res);
      onCompleted(res.profile, res.vibe_dna);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to extract Vibe DNA");
    } finally {
      setExtracting(false);
    }
  }

  if (!open) return null;

  const isDating = activeMode === "dating";
  const nextSampleClip =
    DEMO_SPOKEN_CLIPS[activeMode][
      Math.min(turnIndex, DEMO_SPOKEN_CLIPS[activeMode].length - 1)
    ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-md">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-3xl border border-white/15 bg-[#0C0C14] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div>
            <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-rose-400">
              <Mic className="h-3.5 w-3.5" />
              Zero-Typing Spoken Vibe Interview • 16 kHz WAV → Qwen4 MLX
            </div>
            <h2 className="mt-0.5 text-lg font-bold text-white">
              {completedResult
                ? "Your Dual-Vector Vibe DNA Is Live"
                : "Talk Like a Friend — Zero Bio Forms"}
            </h2>
          </div>
          <button
            onClick={onClose}
            className="rounded-full p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {/* Local-First Privacy Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-400/20 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-200">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <Lock className="h-3.5 w-3.5 text-emerald-400" />
              Local-First Privacy: raw 16 kHz audio discarded by default
            </span>
            <div className="flex items-center gap-3 text-[11px]">
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={storeExcerptsConsent}
                  onChange={(e) => setStoreExcerptsConsent(e.target.checked)}
                  className="accent-emerald-400"
                />
                Save quotable excerpts
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-zinc-300">
                <input
                  type="checkbox"
                  checked={storeAudioConsent}
                  onChange={(e) => setStoreAudioConsent(e.target.checked)}
                  className="accent-rose-400"
                />
                Retain raw audio
              </label>
            </div>
          </div>

          {error && (
            <div className="rounded-2xl border border-rose-500/35 bg-rose-500/15 px-4 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          {!completedResult ? (
            <>
              {/* Spoken Conversation Stream */}
              <div className="space-y-3">
                {turns.map((t, idx) => (
                  <div
                    key={idx}
                    className={`flex flex-col ${
                      t.role === "user" ? "items-end" : "items-start"
                    }`}
                  >
                    <div
                      className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                        t.role === "user"
                          ? isDating
                            ? "bg-gradient-to-r from-rose-500 to-fuchsia-600 text-white"
                            : "bg-gradient-to-r from-cyan-500 to-violet-600 text-white"
                          : "border border-white/10 bg-white/[0.05] text-zinc-100"
                      }`}
                    >
                      <p>{t.text}</p>
                      {t.role === "assistant" && t.audioWavBase64 && (
                        <div className="mt-2.5 flex items-center justify-between gap-3 border-t border-white/10 pt-2 text-[11px] text-zinc-400">
                          <button
                            type="button"
                            onClick={() => playWavBase64(t.audioWavBase64)}
                            className="inline-flex items-center gap-1.5 font-semibold text-white hover:text-rose-300"
                          >
                            <Play className="h-3 w-3 fill-current" />
                            Play 16 kHz Host Voice
                          </button>
                          <span className="inline-flex items-center gap-1">
                            <Volume2 className="h-3 w-3 text-fuchsia-400" />
                            {t.provider ? `${t.provider}` : "local-tts"}
                            {t.ttftMs ? ` • TTFT ${t.ttftMs}ms` : ""}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                ))}

                {streamingDraft && (
                  <div className="max-w-[85%] rounded-2xl border border-violet-400/30 bg-violet-500/10 px-4 py-3 text-sm text-zinc-100">
                    {streamingDraft}
                    <span className="ml-1 inline-block h-3 w-1.5 animate-pulse bg-violet-400" />
                  </div>
                )}
              </div>

              {/* Controls: Live 16 kHz Mic OR 1-Tap Spoken Turn */}
              <div className="rounded-2xl border border-white/10 bg-black/40 p-4 space-y-3">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>
                    Spoken Turn {Math.min(turnIndex + 1, 3)} of 3
                  </span>
                  <span>
                    {isRecording
                      ? "Recording 16 kHz mono PCM..."
                      : "Zero typing required"}
                  </span>
                </div>

                {liveCaption && (
                  <p className="rounded-xl bg-white/[0.04] px-3 py-2 text-xs italic text-zinc-200">
                    &ldquo;{liveCaption}&rdquo;
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-2.5">
                  {!isRecording ? (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={startMicCapture}
                      className={`inline-flex flex-1 items-center justify-center gap-2 rounded-2xl py-3 text-xs font-bold text-white shadow-lg transition disabled:opacity-40 ${
                        isDating
                          ? "bg-gradient-to-r from-rose-500 to-fuchsia-600"
                          : "bg-gradient-to-r from-cyan-500 to-violet-600"
                      }`}
                    >
                      <Mic className="h-4 w-4" />
                      Hold / Tap to Speak (16 kHz Mic)
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={stopMicAndSend}
                      className="inline-flex flex-1 items-center justify-center gap-2 rounded-2xl bg-amber-500 py-3 text-xs font-bold text-black shadow-lg"
                    >
                      <Square className="h-3.5 w-3.5 fill-current" />
                      Stop &amp; Send Spoken Turn
                    </button>
                  )}

                  {turnIndex < 3 && (
                    <button
                      type="button"
                      disabled={busy || isRecording}
                      onClick={() => sendSpokenTurn(nextSampleClip)}
                      className="rounded-2xl border border-white/15 bg-white/[0.05] px-4 py-3 text-xs font-semibold text-zinc-200 transition hover:bg-white/10 disabled:opacity-40"
                    >
                      🎙️ Simulate Spoken Clip #{turnIndex + 1}
                    </button>
                  )}
                </div>

                {(readyToComplete || turnIndex >= 1) && (
                  <button
                    type="button"
                    disabled={extracting || busy}
                    onClick={handleExtractVibeDna}
                    className="flex w-full items-center justify-center gap-2 rounded-2xl border border-emerald-400/40 bg-emerald-500/20 py-3 text-xs font-bold text-emerald-200 transition hover:bg-emerald-500/30 disabled:opacity-40"
                  >
                    <Sparkles className="h-4 w-4" />
                    {extracting
                      ? "Extracting Dual-Vector Vibe DNA (Pydantic v2 + Qdrant)..."
                      : readyToComplete
                      ? "Complete & Embed Dual Vectors into Qdrant →"
                      : "Extract Dual-Vector Vibe DNA Now →"}
                  </button>
                )}
              </div>
            </>
          ) : (
            /* Extracted Dual-Vector Vibe DNA Showcase Card */
            <div className="space-y-4">
              <div className="rounded-2xl border border-emerald-400/30 bg-emerald-500/10 p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-bold text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" />
                    Dual Vectors Embedded in Qdrant (`roxa_vibes`, 384-dim Cosine)
                  </span>
                  <span className="inline-flex items-center gap-1 text-[11px] text-zinc-400">
                    <Cpu className="h-3.5 w-3.5 text-violet-400" />
                    {completedResult.provider}/{completedResult.model} (
                    {completedResult.latency_ms}ms)
                  </span>
                </div>
                <h3 className="mt-2 text-base font-bold text-white">
                  {completedResult.vibe_dna.persona_headline}
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-zinc-200">
                  {completedResult.vibe_dna.synthesized_bio}
                </p>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-2xl border border-rose-500/25 bg-rose-500/10 p-3.5">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-rose-300">
                    Vector 1 • Who I Am
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-zinc-200">
                    {completedResult.vibe_dna.who_i_am_summary}
                  </p>
                </div>
                <div className="rounded-2xl border border-cyan-400/25 bg-cyan-500/10 p-3.5">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-cyan-300">
                    Vector 2 • Who I Vibe With
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-zinc-200">
                    {completedResult.vibe_dna.who_i_vibe_with_summary}
                  </p>
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2 text-xs">
                <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-3.5">
                  <div className="font-semibold text-zinc-300">
                    Values &amp; Humor Style
                  </div>
                  <p className="mt-1 text-zinc-400">
                    Values: {completedResult.vibe_dna.core_values.join(", ")}
                  </p>
                  <p className="mt-1 text-zinc-400">
                    Humor: {completedResult.vibe_dna.humor_style}
                  </p>
                </div>
                <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-3.5">
                  <div className="font-semibold text-zinc-300">
                    Cadence &amp; Dealbreakers
                  </div>
                  <p className="mt-1 text-zinc-400">
                    Cadence: {completedResult.vibe_dna.communication_cadence}
                  </p>
                  <p className="mt-1 text-rose-300">
                    Dealbreakers:{" "}
                    {completedResult.vibe_dna.dealbreakers.join(" • ")}
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={onClose}
                className="w-full rounded-2xl bg-white py-3 text-xs font-bold text-black transition hover:bg-zinc-200"
              >
                View My Updated Dual-Vector Daily Slate →
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
