"""Audio utilities for the ASR pipeline (stdlib ``wave`` + numpy only).

The whole pipeline standardizes on 16 kHz mono — the rate faster-whisper
consumes natively. These helpers convert everything else into that shape:
WAV files of any sample rate/channel count, float32 streaming buffers and
int16 PCM frames coming from the browser's tabCapture.
"""
from __future__ import annotations

import io
import wave
from dataclasses import dataclass
from typing import List, Tuple

import numpy as np

# The single canonical rate of the pipeline (Whisper's native rate).
PCM_SAMPLE_RATE = 16_000

# WAV uploads are bounded separately from subtitle uploads (they are audio,
# not text, and legitimately larger). Mirrors server.max_audio_mb.
MAX_WAV_BYTES = 20 * 1024 * 1024


class AudioFormatError(ValueError):
    """Raised when uploaded audio is not a decodable WAV file."""


@dataclass(frozen=True)
class DecodedAudio:
    """Mono float32 PCM at ``sample_rate`` plus the original channel count."""

    samples: np.ndarray        # float32, shape (n,)
    sample_rate: int
    channels: int

    @property
    def duration(self) -> float:
        return len(self.samples) / float(self.sample_rate)


def int16_to_float32(pcm: np.ndarray) -> np.ndarray:
    """Convert int16 PCM in [-32768, 32767] to float32 in [-1, 1]."""
    arr = np.asarray(pcm, dtype=np.int16)
    out = arr.astype(np.float32) / 32768.0
    return out


def float32_to_int16(samples: np.ndarray) -> np.ndarray:
    """Convert float32 [-1, 1] to int16 PCM, clipping out-of-range values."""
    arr = np.asarray(samples, dtype=np.float32)
    clipped = np.clip(arr, -1.0, 1.0)
    return (clipped * 32767.0).astype(np.int16)


def downmix_to_mono(samples: np.ndarray, channels: int) -> np.ndarray:
    """Average interleaved multi-channel PCM down to one channel."""
    if channels <= 1:
        return samples
    n = len(samples) // channels
    return samples[:n * channels].reshape(n, channels).mean(axis=1)


def resample_linear(samples: np.ndarray, src_rate: int,
                    dst_rate: int = PCM_SAMPLE_RATE) -> np.ndarray:
    """Resample by linear interpolation (cheap, good enough for ASR input).

    Linear interpolation on speech at 16 kHz targets adds negligible error
    compared to model noise; it also keeps this module free of scipy.
    """
    if src_rate == dst_rate or len(samples) == 0:
        return samples
    duration = len(samples) / float(src_rate)
    n_out = max(1, int(round(duration * dst_rate)))
    src_x = np.arange(len(samples), dtype=np.float64)
    dst_x = np.arange(n_out, dtype=np.float64) * (len(samples) - 1) / (n_out - 1) \
        if n_out > 1 else np.zeros(1)
    return np.interp(dst_x, src_x, samples.astype(np.float64)).astype(np.float32)


def decode_wav(raw: bytes) -> DecodedAudio:
    """Decode a WAV file (PCM 16-bit) to mono float32 at its own rate.

    Accepts any channel count and any sample rate; returns the audio as-is
    (mono float32 at ``sample_rate``) so callers decide whether to resample.
    """
    if len(raw) > MAX_WAV_BYTES:
        raise AudioFormatError(
            f"WAV upload is {len(raw)} bytes; limit is {MAX_WAV_BYTES}.")
    try:
        with wave.open(io.BytesIO(raw), "rb") as w:
            channels = w.getnchannels()
            width = w.getsampwidth()
            rate = w.getframerate()
            frames = w.getnframes()
            if width != 2:
                raise AudioFormatError(
                    f"only 16-bit PCM WAV is supported (got {width * 8}-bit).")
            if channels < 1:
                raise AudioFormatError("WAV has zero channels.")
            pcm = np.frombuffer(w.readframes(frames), dtype=np.int16)
    except wave.Error as exc:
        raise AudioFormatError(f"not a valid WAV file: {exc}") from exc
    if len(pcm) == 0:
        raise AudioFormatError("WAV file contains no audio frames.")
    mono = downmix_to_mono(pcm, channels)
    return DecodedAudio(int16_to_float32(mono), rate, channels)


def wav_bytes_to_16k_mono(raw: bytes) -> np.ndarray:
    """One-shot helper: WAV file bytes -> float32 mono samples at 16 kHz."""
    decoded = decode_wav(raw)
    mono = decoded.samples
    return resample_linear(mono, decoded.sample_rate).astype(np.float32)


def to_16k_mono(samples: np.ndarray, sample_rate: int, channels: int = 1
                ) -> np.ndarray:
    """Normalize a live buffer (e.g. tabCapture frames) to 16 kHz mono."""
    if channels != 1:
        samples = downmix_to_mono(samples, channels)
    return resample_linear(samples, sample_rate).astype(np.float32)


def rms(samples: np.ndarray) -> float:
    """Root-mean-square level of a buffer (used by the energy VAD)."""
    if len(samples) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples.astype(np.float64)))))


def make_tone(seconds: float, freq_hz: float = 220.0,
              rate: int = PCM_SAMPLE_RATE, amplitude: float = 0.8
              ) -> np.ndarray:
    """Synthesize a sine 'speech' tone — used by tests and the mock engine."""
    n = int(round(seconds * rate))
    t = np.arange(n, dtype=np.float64) / rate
    tone = amplitude * np.sin(2 * np.pi * freq_hz * t)
    return tone.astype(np.float32)


def make_silence(seconds: float, rate: int = PCM_SAMPLE_RATE) -> np.ndarray:
    return np.zeros(int(round(seconds * rate)), dtype=np.float32)


def make_speech_pattern(gaps: List[Tuple[float, float]],
                         rate: int = PCM_SAMPLE_RATE) -> np.ndarray:
    """Concatenate (speech_seconds, silence_seconds) pairs into one buffer.

    The mock ASR engine detects exactly these runs via its energy VAD, so
    tests get deterministic, verifiable timestamps.
    """
    parts: List[np.ndarray] = []
    for speech_s, silence_s in gaps:
        parts.append(make_tone(speech_s, rate=rate))
        parts.append(make_silence(silence_s, rate=rate))
    return np.concatenate(parts) if parts else make_silence(0, rate)
