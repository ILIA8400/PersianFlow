"""Ollama-backed translation engine (primary candidate: TranslateGemma 4B).

Ollama owns the model lifecycle: ``load()`` verifies that the server is
reachable and the configured model exists, while the weights stay inside the
Ollama server process. ``unload()`` therefore only marks the engine as
not-ready locally; freeing model memory is done with ``ollama stop <model>``
or the Ollama model management controls.

Model reference: https://ollama.com/library/translategemma (4B: 3.3 GB
download, ~8 GB RAM recommended, built on Gemma 3, 55 languages).
"""

from __future__ import annotations

import logging
from typing import Optional

import requests

from ..core.errors import EngineNotAvailableError, TranslationFailedError
from ..core.prompts import build_prompt, get_prompt_template
from ..utils.lang_codes import normalize_language
from .base import TranslationEngine, validate_segment

logger = logging.getLogger(__name__)

_DEFAULT_HEALTH_TIMEOUT = 10.0


class OllamaTranslationEngine(TranslationEngine):
    """Talks to a local Ollama server (default model: translategemma:4b)."""

    name = "ollama"

    def __init__(self, model: str = "translategemma:4b",
                 url: str = "http://localhost:11434",
                 prompt_version: str = "v1",
                 custom_prompt_file: Optional[str] = None,
                 timeout_seconds: float = 300.0,
                 temperature: Optional[float] = 0.0,
                 num_threads: Optional[int] = None,
                 max_input_chars: int = 5000) -> None:
        self.model = model
        self.url = url.rstrip("/")
        self.prompt_template = get_prompt_template(prompt_version, custom_prompt_file)
        self.timeout_seconds = float(timeout_seconds)
        self.max_input_chars = int(max_input_chars)
        self.options: dict = {}
        if temperature is not None:
            self.options["temperature"] = temperature
        if num_threads:
            self.options["num_thread"] = int(num_threads)
        self._loaded = False

    def load(self) -> None:
        """Verify the server is reachable and the model is present."""
        try:
            response = requests.get(f"{self.url}/api/tags",
                                   timeout=_DEFAULT_HEALTH_TIMEOUT)
        except requests.RequestException as exc:
            raise EngineNotAvailableError(
                f"cannot reach Ollama at {self.url}: {exc}"
            ) from exc
        if response.status_code != 200:
            raise EngineNotAvailableError(
                f"Ollama at {self.url} returned HTTP {response.status_code}"
            )
        try:
            models = {m.get("name", "") for m in response.json().get("models", [])}
        except ValueError as exc:
            raise EngineNotAvailableError(
                f"Ollama returned invalid JSON: {exc}"
            ) from exc
        requested_base = self.model.split(":", 1)[0]
        installed_bases = {m.split(":", 1)[0] for m in models}
        if self.model not in models and requested_base not in installed_bases:
            raise EngineNotAvailableError(
                f"model '{self.model}' is not present in Ollama "
                f"(available: {sorted(models) or 'none'}). "
                f"Run: ollama pull {self.model}"
            )
        self._loaded = True

    def unload(self) -> None:
        """Weights live in the Ollama server process; nothing to free here."""
        self._loaded = False

    def is_loaded(self) -> bool:
        return self._loaded

    def info(self) -> dict:
        return {**super().info(), "model": self.model, "url": self.url}

    def translate(self, text: str, source_language: str = "en",
                  target_language: str = "fa",
                  context: Optional[str] = None) -> str:
        validate_segment(text, self.max_input_chars)
        prompt = build_prompt(
            self.prompt_template, text,
            normalize_language(source_language), normalize_language(target_language),
            context=context,
        )
        payload = {"model": self.model, "prompt": prompt, "stream": False}
        if self.options:
            payload["options"] = self.options
        try:
            response = requests.post(f"{self.url}/api/generate", json=payload,
                                     timeout=self.timeout_seconds)
        except requests.RequestException as exc:
            raise EngineNotAvailableError(
                f"Ollama request failed: {exc}"
            ) from exc
        if response.status_code == 404:
            raise EngineNotAvailableError(
                f"Ollama does not have model '{self.model}'; "
                f"run: ollama pull {self.model}"
            )
        if response.status_code != 200:
            raise TranslationFailedError(
                f"Ollama returned HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise TranslationFailedError(
                "Ollama returned a non-JSON response"
            ) from exc
        output = (data.get("response") or "").strip()
        if not output:
            raise TranslationFailedError("Ollama returned an empty translation")
        return _clean_output(output)


def _clean_output(text: str) -> str:
    """Remove common LLM artifacts (code fences, wrapping quotes)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in "\"'\u00ab\u201c":
        cleaned = cleaned[1:-1].strip()
    return cleaned
