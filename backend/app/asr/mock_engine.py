"""Offline mock ASR engine — no model, no network, real timestamps.

It runs a genuine energy VAD (RMS threshold with hangover) over the audio
and emits one segment per contiguous speech run, so timestamp behavior is
deterministic and verifiable in tests without any model download. The
recognized text is synthesized from the audio itself (duration bucketing),
which exercises the full pipeline honestly: chunking, WebSocket flow,
translation wiring and session handling.
"""
from __future__ import annotations



import numpy as np

from .audio import PCM_SAMPLE_RATE, rms, to_16k_mono
from .base import AsrEngine, AsrSegment

# VAD parameters (tuned so a 220 Hz test tone at amplitude 0.8 is "speech"
# while digital silence is not).
_VAD_FRAME_MS = 30          # analysis frame length
_VAD_THRESHOLD = 0.02       # RMS above this counts as speech
_VAD_HANGOVER_MS = 360      # keep a run open this long after silence starts
_MIN_SEGMENT_MS = 120       # shorter bursts are treated as noise
_MAX_SEGMENT_S = 30.0       # long runs are split so text stays bounded

_WORD_BANK = [
    "this is a local speech test",
    "the overlay should show this line",
    "audio mode runs entirely offline",
    "timestamps come from the energy detector",
    "translation follows in the same pipeline",
]


def energy_vad_segments(samples: np.ndarray, sample_rate: int = PCM_SAMPLE_RATE,
                        threshold: float = _VAD_THRESHOLD,
                        frame_ms: int = _VAD_FRAME_MS,
                        hangover_ms: int = _VAD_HANGOVER_MS,
                        min_segment_ms: int = _MIN_SEGMENT_MS
                        ) -> List[tuple[float, float]]:
    """Split a mono buffer into (start, end) speech runs in seconds.

    Pure-function VAD so both the mock engine and unit tests can reuse it.
    """
    if len(samples) == 0:
        return []
    frame = max(1, int(sample_rate * frame_ms / 1000))
    hangover = max(0, int(sample_rate * hangover_ms / 1000))
    min_len = max(1, int(sample_rate * min_segment_ms / 1000))

    runs: List[tuple[float, float]] = []
    n_frames = int(np.ceil(len(samples) / frame))
    open_start: Optional[int] = None
    last_voice: Optional[int] = None

    for i in range(n_frames):
        chunk = samples[i * frame:(i + 1) * frame]
        if rms(chunk) > threshold:
            if open_start is None:
                open_start = i * frame
            last_voice = min((i + 1) * frame, len(samples))
        elif open_start is not None:
            if (i + 1) * frame - last_voice > hangover:
                end = min(last_voice, len(samples))
                if end - open_start >= min_len:
                    runs.append((open_start / sample_rate,
                                 end / sample_rate))
                open_start, last_voice = None, None

    if open_start is not None and last_voice is not None:
        end = min(last_voice, len(samples))
        if end - open_start >= min_len:
            runs.append((open_start / sample_rate, end / sample_rate))
    return runs


class MockAsrEngine(AsrEngine):
    """Deterministic offline ASR double (tests, demos, CI)."""

    name = "mock"

    def __init__(self, sample_rate: int = PCM_SAMPLE_RATE) -> None:
        self._loaded = False

    def load(self) -> None:
        self._loaded = True

    def unload(self) -> None:
        self._loaded = False

    def is_loaded(self) -> bool:
        return self._loaded

    def transcribe(self, samples: List[float], sample_rate: int,
                   offset: float = 0.0) -> List[AsrSegment]:
        self.ensure_loaded()
        arr = to_16k_mono(np.asarray(samples, dtype=np.float32), sample_rate)
        segments: List[AsrSegment] = []
        for start, end in energy_vad_segments(arr):
            # Long runs split at _MAX_SEGMENT_S so text length stays bounded.
            cursor = start
            idx = 0
            while cursor < end:
                stop = min(cursor + _MAX_SEGMENT_S, end)
                if stop - cursor < 0.05:  # ignore <50 ms leftovers
                    break
                idx = idx % len(_WORD_BANK)
                segments.append(AsrSegment(
                    start=round(offset + cursor, 3),
                    end=round(offset + stop, 3),
                    text=_WORD_BANK[idx]))
                idx += 1
                cursor = stop
        return segments
