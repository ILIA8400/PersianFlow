"""Speech-to-text engines for Phase 5 (audio mode).

Interface contract mirrors the translation engines: every ASR backend —
faster-whisper, mock — implements :class:`AsrEngine` so models can be swapped
without touching the server or the pipeline.
"""
from __future__ import annotations

from .audio import (PCM_SAMPLE_RATE, decode_wav, downmix_to_mono,
                    float32_to_int16, int16_to_float32, resample_linear)
from .base import AsrEngine, AsrNotAvailableError, AsrSegment, AsrFailedError
from .factory import SUPPORTED_ASR_ENGINES, create_asr_engine
from .mock_engine import MockAsrEngine

__all__ = [
    "AsrEngine", "AsrSegment", "AsrNotAvailableError", "AsrFailedError",
    "SUPPORTED_ASR_ENGINES", "create_asr_engine",
    "MockAsrEngine",
    "PCM_SAMPLE_RATE", "decode_wav", "downmix_to_mono",
    "float32_to_int16", "int16_to_float32", "resample_linear",
]
