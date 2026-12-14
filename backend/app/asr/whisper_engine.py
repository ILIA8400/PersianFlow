"""faster-whisper ASR engine (Phase 5): `base.en` / `small.en`, INT8, CPU.

Mirrors :class:`CTranslate2NllbEngine` conventions: the heavy dependency
(``faster_whisper``) is imported lazily inside ``load()`` so mock/ollama-only
installs never pay for it, and model weights live under ``models/`` (git
ignored). faster-whisper ships its own Silero VAD — enabled with
``vad_filter=True`` — which is used here as the primary voice gate; the
fallback documented in ``stream.py`` covers the Silero-optional requirement.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

import numpy as np

from ..core.config import AppConfig
from .audio import PCM_SAMPLE_RATE, to_16k_mono
from .base import AsrEngine, AsrFailedError, AsrNotAvailableError, AsrSegment

logger = logging.getLogger(__name__)


class FasterWhisperEngine(AsrEngine):
    """Whisper ASR via faster-whisper (CTranslate2 backend, INT8 on CPU)."""

    name = "whisper"

    def __init__(self, model_size: str = "base.en",
                 download_root: Optional[str] = None,
                 device: str = "cpu", compute_type: str = "int8",
                 beam_size: int = 1,
                 cpu_threads: int = 2,
                 language: str = "en",
                 vad_filter: bool = True) -> None:
        if not Path(model_size).is_absolute() and "." in model_size and not model_size.endswith(".en"):
            raise ValueError(f"model must be a Whisper size (got {model_size!r})")
        self.model = model_size
        self.download_root = download_root
        self.device = device
        self.compute_type = compute_type
        self.beam_size = int(beam_size)
        self.cpu_threads = int(cpu_threads)
        self.language = language
        self.vad_filter = bool(vad_filter)
        self._model = None

    def load(self) -> None:
        if self.is_loaded():
            return
        try:
            from faster_whisper import WhisperModel  # lazy: heavy optional dep
        except ImportError as exc:
            raise AsrNotAvailableError(
                "faster_whisper is not installed. "
                "Run: pip install faster-whisper"
            ) from exc

        if Path(self.model).is_absolute() and not (Path(self.model) / 'model.bin').is_file():
            raise AsrNotAvailableError('Install Whisper from PersianFlow > Models.')
        if self.download_root is not None and not Path(self.download_root).exists():
            Path(self.download_root).mkdir(parents=True, exist_ok=True)
        try:
            self._model = WhisperModel(
                self.model,
                device=self.device,
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
                download_root=self.download_root,
            )
        except Exception as exc:
            raise AsrNotAvailableError(
                f"failed to load the Whisper model '{self.model}': {exc}"
            ) from exc

    def unload(self) -> None:
        self._model = None

    def is_loaded(self) -> bool:
        return self._model is not None

    def info(self) -> dict:
        return {**super().info(),
                "device": self.device, "compute_type": self.compute_type,
                "beam_size": self.beam_size, "language": self.language,
                "vad_filter": self.vad_filter}

    def transcribe(self, samples: List[float], sample_rate: int,
                   offset: float = 0.0) -> List[AsrSegment]:
        self.ensure_loaded()
        audio = to_16k_mono(np.asarray(samples, dtype=np.float32), sample_rate)
        if len(audio) == 0:
            return []
        try:
            segments_iter, _info = self._model.transcribe(
                audio,
                language=self.language,
                beam_size=self.beam_size,
                vad_filter=self.vad_filter,
            )
            out: List[AsrSegment] = []
            for seg in segments_iter:
                text = (seg.text or "").strip()
                if not any(ch.isalnum() for ch in text):
                    continue
                start = offset + max(0.0, float(seg.start))
                end = offset + min(len(audio) / PCM_SAMPLE_RATE, float(seg.end))
                if end - start < 0.05:
                    continue
                out.append(AsrSegment(round(start, 3), round(end, 3), text))
            return out
        except AsrNotAvailableError:
            raise
        except Exception as exc:
            raise AsrFailedError(f"whisper transcription failed: {exc}") from exc


def whisper_engine_from_config(config: AppConfig) -> FasterWhisperEngine:
    """Build the Whisper engine from the ``asr`` config section."""
    asr = config.asr
    return FasterWhisperEngine(
        model_size=asr.whisper_model,
        download_root=asr.model_dir or None,
        device=asr.device,
        compute_type=asr.compute_type,
        beam_size=asr.beam_size,
        cpu_threads=asr.cpu_threads,
        vad_filter=asr.vad_filter,
    )
