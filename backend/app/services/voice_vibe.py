"""Voice Vibe Prompt audio utilities — zero-dependency RIFF/WAV inspection & synthesis.

Adapted from legacy Roxa `app/voice.py` to power interactive Voice Vibe cards
on the Social & Dating Discovery Feed:
- Validates uploaded RIFF/WAV voice prompt clips (`inspect_wav`).
- Synthesizes deterministic, playable 16 kHz mono WAV cadence previews and
  normalized waveform amplitude bars (`synthesize_vibe_preview`) so every
  Voice Vibe prompt card has instant audio + visual waveform bars offline.
"""
from __future__ import annotations

import base64
import hashlib
import io
import math
import re
import struct
import wave


class VoiceInputError(ValueError):
    """Malformed audio bytes or invalid RIFF/WAV framing."""


def inspect_wav(wav_bytes: bytes) -> dict[str, int]:
    """Validate RIFF/WAV headers and return audio metadata."""
    if len(wav_bytes) < 44 or not wav_bytes.startswith(b"RIFF"):
        raise VoiceInputError("Audio payload is not a valid RIFF/WAV stream.")
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            n_frames = wf.getnframes()
    except wave.Error as exc:
        raise VoiceInputError(f"Invalid WAV header: {exc}") from exc
    duration_ms = round((n_frames / max(sample_rate, 1)) * 1000)
    return {
        "channels": channels,
        "sample_width_bytes": sample_width,
        "sample_rate_hz": sample_rate,
        "duration_ms": duration_ms,
    }


def waveform_bars_for_text(text: str, bars: int = 28) -> list[float]:
    """Generate deterministic normalized [0.18..1.0] waveform bars from a voice script."""
    seed = hashlib.sha256((text or "roxa").encode("utf-8")).digest()
    out: list[float] = []
    for idx in range(max(4, bars)):
        b = seed[idx % len(seed)]
        envelope = math.sin(math.pi * (idx + 0.5) / max(4, bars))
        val = 0.20 + 0.80 * ((b / 255.0) * 0.65 + envelope * 0.35)
        out.append(round(min(1.0, max(0.18, val)), 2))
    return out


def synthesize_vibe_preview(text: str, sample_rate: int = 16000) -> dict:
    """Synthesize a warm, playable 16-bit PCM WAV cadence preview + waveform bars."""
    words = re.findall(r"[A-Za-z0-9]+", text or "vibe")
    duration_ms = min(1400, max(240, len(words) * 65))
    n_samples = max(1, int(sample_rate * duration_ms / 1000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            word_idx = (
                min(len(words) - 1, int(i * max(1, len(words)) / n_samples))
                if words
                else 0
            )
            # Warm pentatonic chime cadence (pleasant ambient vibe note)
            scale = (220.0, 261.63, 293.66, 329.63, 392.0)
            pitch = scale[(len(words[word_idx]) + word_idx) % len(scale)] if words else 261.63
            env = math.sin(math.pi * min(1.0, (i % 800) / 800.0))
            fade = min(1.0, min(i, n_samples - i) / 400.0)
            val = int(4200 * env * fade * math.sin(2.0 * math.pi * pitch * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    wav_bytes = buf.getvalue()
    return {
        "audio_wav_base64": base64.b64encode(wav_bytes).decode("ascii"),
        "sample_rate_hz": sample_rate,
        "duration_ms": duration_ms,
        "waveform": waveform_bars_for_text(text),
    }
