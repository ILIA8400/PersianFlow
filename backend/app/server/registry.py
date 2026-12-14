"""Lazy, thread-safe engine registry (one instance per engine name)."""
from __future__ import annotations

import threading

from ..core.config import AppConfig
from ..core.factory import SUPPORTED_ENGINES, create_engine
from ..engines.base import TranslationEngine
from ..engines.ct2_nllb_engine import CTranslate2NllbEngine

# Short human-readable descriptions used by GET /api/models.
_ENGINE_DESCRIPTIONS = {
    "api": "Cloud translation with OpenAI or OpenRouter (opt-in)",
    "ollama": "TranslateGemma 4B served by the local Ollama service "
              "(higher quality, ~8 GB RAM class)",
    "nllb": "NLLB-200-distilled-600M via CTranslate2 INT8 in-process "
            "(light, ~1.4 GB RAM)",
    "mock": "Offline test double - no model, no network",
}


class EngineRegistry:
    """Creates/caches engine instances; heavy loading happens on demand."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._engines: dict[str, TranslationEngine] = {}
        self._lock = threading.Lock()

    def get(self, name: str | None = None) -> TranslationEngine:
        name = (name or self.config.default_engine).strip().lower()
        with self._lock:
            eng = self._engines.get(name)
            if eng is not None:
                return eng
            if name not in SUPPORTED_ENGINES:
                raise ValueError(
                    f"Unknown engine '{name}'. Available: "
                    f"{', '.join(sorted(SUPPORTED_ENGINES))}")
            eng = create_engine(name, self.config)
            self._engines[name] = eng
            return eng

    def list_info(self) -> list[dict]:
        out = []
        for name in sorted(SUPPORTED_ENGINES):
            eng = self._engines.get(name)
            info = eng.info() if eng is not None else None
            out.append({
                "name": name,
                "description": _ENGINE_DESCRIPTIONS.get(name, ""),
                "loaded": bool(info and info.get("loaded")),
                "active_default": name == self.config.default_engine,
            })
        return out

    def unload_all(self) -> None:
        with self._lock:
            for eng in self._engines.values():
                try:
                    eng.unload()
                except Exception:
                    pass


def maybe_unload(engine: TranslationEngine, config: AppConfig) -> None:
    """Free model RAM after a big batch when server.auto_unload is enabled.

    Only applies to in-process engines (CTranslate2/NLLB); the Ollama
    service manages its own residency via keep_alive.
    """
    if not config.server.auto_unload:
        return
    try:
        if isinstance(engine, CTranslate2NllbEngine):
            engine.unload()
    except Exception:
        pass
