"""Lazy, thread-safe ASR engine registry (one instance per engine name).

Mirrors :class:`app.server.registry.EngineRegistry`: one Whisper model
instance is shared by every connection/requests instead of reloading per
call; mock engines are cheap either way.
"""
from __future__ import annotations

import threading

from ..core.config import AppConfig
from .base import AsrEngine
from .factory import SUPPORTED_ASR_ENGINES, create_asr_engine


class AsrEngineRegistry:
    """Creates/caches ASR engine instances; heavy loading is on demand."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._engines: dict[str, AsrEngine] = {}
        self._lock = threading.Lock()

    def get(self, name: str | None = None) -> AsrEngine:
        name = (name or self.config.asr.engine or "whisper").strip().lower()
        with self._lock:
            eng = self._engines.get(name)
            if eng is not None:
                return eng
            if name not in SUPPORTED_ASR_ENGINES:
                raise ValueError(
                    f"Unknown ASR engine '{name}'. Available: "
                    f"{', '.join(sorted(SUPPORTED_ASR_ENGINES))}")
            eng = create_asr_engine(name, self.config)
            self._engines[name] = eng
            return eng

    def list_info(self) -> list[dict]:
        out = []
        for name in sorted(SUPPORTED_ASR_ENGINES):
            eng = self._engines.get(name)
            info = eng.info() if eng is not None else None
            out.append({
                "name": name,
                "loaded": bool(info and info.get("loaded")),
                "active_default": name == self.config.asr.engine,
            })
        return out
