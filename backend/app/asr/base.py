"""Abstract ASR engine interface (Phase 5, audio mode).

Every speech-to-text backend implements this contract, mirroring how
:class:`TranslationEngine` works for translators: ``load/unload/is_loaded``
plus one operation — ``transcribe`` — that turns a chunk of 16 kHz mono PCM
into timestamped text segments.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional

from ..core.errors import AppError


class AsrError(AppError):
    """Base class for ASR-specific errors."""


class AsrNotAvailableError(AsrError):
    """The ASR backend or its model is unreachable (missing dependency,
    missing model directory, failed load)."""


class AsrFailedError(AsrError):
    """Transcription failed after reaching the ASR backend."""


@dataclass(frozen=True)
class AsrSegment:
    """One timestamped stretch of recognized speech (seconds, absolute)."""

    start: float
    end: float
    text: str

    def as_dict(self) -> dict:
        return {"start": round(self.start, 3), "end": round(self.end, 3),
                "text": self.text}

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise ValueError(
                f"invalid segment times: start={self.start}, end={self.end}")
        if not self.text.strip():
            raise ValueError("segment text must not be empty")


class AsrEngine(ABC):
    """Common interface implemented by every ASR engine.

    Input convention: mono float32 PCM samples at ``sample_rate`` (normally
    16 000 Hz — the rate Whisper uses). Engines may internally resample,
    but the callers' contract is 16 kHz mono.
    """

    name: str = "base"

    @abstractmethod
    def load(self) -> None:
        """Prepare the engine (download/load model weights). Idempotent."""

    @abstractmethod
    def unload(self) -> None:
        """Release model RAM. Idempotent."""

    @abstractmethod
    def is_loaded(self) -> bool:
        """Return True when the engine is ready to transcribe."""

    @abstractmethod
    def transcribe(self, samples: List[float], sample_rate: int,
                   offset: float = 0.0) -> List[AsrSegment]:
        """Transcribe one buffer of mono PCM audio.

        Args:
            samples: float32 samples in [-1, 1].
            sample_rate: the rate of ``samples`` (engines resample if needed).
            offset: absolute start time of this buffer in the stream, added
                to every returned segment so callers get wall-clock times.

        Returns:
            Timestamped segments with ``offset`` already applied.

        Raises:
            AsrNotAvailableError: model/dependency missing.
            AsrFailedError: transcription failed after reaching the backend.
        """

    def ensure_loaded(self) -> None:
        if not self.is_loaded():
            self.load()

    def info(self) -> dict:
        return {
            "engine": self.name,
            "model": getattr(self, "model", None),
            "loaded": self.is_loaded(),
        }
