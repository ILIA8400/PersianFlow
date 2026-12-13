"""ASR engine factory — the single name->implementation map (Phase 5).

Mirrors ``app/core/factory.py`` for translation engines: the server, the
scripts and the tests never build ASR engines directly.
"""
from __future__ import annotations

from typing import Optional

from ..core.config import AppConfig
from .base import AsrEngine
from .mock_engine import MockAsrEngine

SUPPORTED_ASR_ENGINES = ("whisper", "mock")


def create_asr_engine(engine_name: Optional[str], config: AppConfig
                      ) -> AsrEngine:
    """Build the ASR engine named ``engine_name`` (or the configured default)."""
    name = (engine_name or config.asr.engine or "whisper").strip().lower()
    if name not in SUPPORTED_ASR_ENGINES:
        raise ValueError(
            f"unknown ASR engine '{engine_name}'. Supported: "
            f"{', '.join(SUPPORTED_ASR_ENGINES)}")

    if name == "whisper":
        # Imported lazily so mock-only environments never pull faster_whisper.
        from .whisper_engine import whisper_engine_from_config
        return whisper_engine_from_config(config)
    return MockAsrEngine()
