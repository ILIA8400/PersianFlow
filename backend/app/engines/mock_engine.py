"""Deterministic mock engine for tests and offline demos.

Translates a few well-known phrases; every other input is returned with a
clearly identifiable prefix. Never performs network or model operations, so
the whole application can be exercised without downloading any model
(``python -m app.cli --engine mock "Hello world"``).
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Sequence

from .base import TranslationEngine, validate_segment

DEFAULT_PHRASES: Dict[str, str] = {
    "Hello": "سلام",
    "Hello world": "سلام دنیا",
    "Thank you": "ممنون",
    "How are you?": "حالت چطوره؟",
    "Good morning": "صبح بخیر",
}


class MockTranslationEngine(TranslationEngine):
    """Offline engine used by unit tests and the ``--engine mock`` CLI mode."""

    name = "mock"
    model = "mock-1.0"

    def __init__(self, mapping: Optional[Dict[str, str]] = None,
                 prefix: str = "[mock] ",
                 max_input_chars: int = 5000,
                 load_delay_seconds: float = 0.0,
                 translate_delay_seconds: float = 0.0) -> None:
        self.mapping = dict(DEFAULT_PHRASES)
        if mapping:
            self.mapping.update(mapping)
        self.prefix = prefix
        self.max_input_chars = int(max_input_chars)
        self.load_delay_seconds = float(load_delay_seconds)
        self.translate_delay_seconds = float(translate_delay_seconds)
        self.calls: List[dict] = []
        self._loaded = False

    def load(self) -> None:
        if self.load_delay_seconds:
            time.sleep(self.load_delay_seconds)
        self._loaded = True

    def unload(self) -> None:
        self._loaded = False

    def is_loaded(self) -> bool:
        return self._loaded

    def translate(self, text: str, source_language: str = "en",
                  target_language: str = "fa",
                  context: Optional[str] = None) -> str:
        validate_segment(text, self.max_input_chars)
        self.ensure_loaded()
        self.calls.append({
            "text": text,
            "source_language": source_language,
            "target_language": target_language,
            "context": context,
        })
        if self.translate_delay_seconds:
            time.sleep(self.translate_delay_seconds)
        return self.mapping.get(text.strip(), f"{self.prefix}{text}")

    def translate_batch(self, texts: Sequence[str], source_language: str = "en",
                        target_language: str = "fa",
                        contexts: Optional[Sequence[Optional[str]]] = None
                        ) -> List[str]:
        # Overridden only to record calls with batch info for assertions.
        texts = list(texts)
        if contexts is not None and len(contexts) != len(texts):
            raise ValueError("contexts length must match texts length")
        contexts = contexts or [None] * len(texts)
        results: List[str] = []
        for text, context in zip(texts, contexts):
            results.append(self.translate(text, source_language, target_language, context))
        return results
