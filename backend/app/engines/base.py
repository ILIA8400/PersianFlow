"""Abstract translation engine interface (spec section 3).

Every engine — Ollama/TranslateGemma, CTranslate2/NLLB, Mock — implements this
contract so models can be swapped without changing business logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional, Sequence


class TranslationEngine(ABC):
    """Common interface implemented by every translation engine."""

    name: str = "base"

    @abstractmethod
    def load(self) -> None:
        """Prepare the engine for translation. Idempotent."""

    @abstractmethod
    def unload(self) -> None:
        """Release resources. Idempotent."""

    @abstractmethod
    def is_loaded(self) -> bool:
        """Return True when the engine is ready to translate."""

    @abstractmethod
    def translate(self, text: str, source_language: str = "en",
                  target_language: str = "fa",
                  context: Optional[str] = None) -> str:
        """Translate one segment and return only the translated text.

        Raises:
            ValueError: for empty or oversized input.
            EngineNotAvailableError: when the backend/model is unreachable.
            TranslationFailedError: when a request fails after reaching the engine.
        """

    def translate_batch(self, texts: Sequence[str], source_language: str = "en",
                        target_language: str = "fa",
                        contexts: Optional[Sequence[Optional[str]]] = None
                        ) -> List[str]:
        """Translate several segments, preserving input order.

        The default implementation is sequential; concrete engines override it
        when they support real batching (e.g. CTranslate2).
        """
        texts = list(texts)
        if contexts is not None and len(contexts) != len(texts):
            raise ValueError("contexts length must match texts length")
        results: List[str] = []
        for index, text in enumerate(texts):
            context = contexts[index] if contexts is not None else None
            results.append(self.translate(text, source_language, target_language, context))
        return results

    def ensure_loaded(self) -> None:
        """Load the engine on first use (lazy loading)."""
        if not self.is_loaded():
            self.load()

    def info(self) -> dict:
        """Status summary used by the CLI, benchmarks and (later) /api/models."""
        return {
            "engine": self.name,
            "model": getattr(self, "model", None),
            "loaded": self.is_loaded(),
        }


def normalize_text(text: str) -> str:
    """Collapse all whitespace runs into single spaces and strip the ends.

    Subtitle lines often carry stray newlines/tabs; engines expect one clean
    line, and timestamps are never part of the text passed here.
    """
    if not text:
        return ""
    return " ".join(text.split())


def validate_segment(text: str, max_chars: Optional[int] = None) -> None:
    """Shared input validation for all engines."""
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if not text.strip():
        raise ValueError("text must not be empty or whitespace-only")
    if max_chars is not None and len(text) > max_chars:
        raise ValueError(
            f"text is {len(text)} characters, max is {max_chars}; "
            "split it into smaller segments"
        )
