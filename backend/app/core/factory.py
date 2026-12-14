"""Single place that maps engine names to implementations (spec section 3).

Keeps the CLI, the benchmark script and (later) the FastAPI layer free of
engine-construction details, so adding a model candidate never touches
business logic.
"""

from __future__ import annotations

import os
from typing import Optional

from .config import AppConfig
from ..engines.base import TranslationEngine
from ..engines.ct2_nllb_engine import CTranslate2NllbEngine
from ..engines.mock_engine import MockTranslationEngine
from ..engines.ollama_engine import OllamaTranslationEngine

SUPPORTED_ENGINES = ("ollama", "nllb", "mock", "api")


def create_engine(engine_name: Optional[str], config: AppConfig, *,
                  model: Optional[str] = None,
                  prompt_version: Optional[str] = None,
                  custom_prompt_file: Optional[str] = None,
                  ollama_url: Optional[str] = None,
                  threads: Optional[int] = None) -> TranslationEngine:
    """Build the engine named ``engine_name`` (or the configured default)."""
    name = (engine_name or config.default_engine or "ollama").lower()
    if name not in SUPPORTED_ENGINES:
        raise ValueError(
            f"unknown engine '{engine_name}'. Supported: {', '.join(SUPPORTED_ENGINES)}"
        )
    if threads is not None and threads < 1:
        raise ValueError("threads must be >= 1")

    prompt_version = prompt_version or config.prompt_version
    custom_prompt_file = custom_prompt_file or config.custom_prompt_file

    if name == "api":
        from ..engines.api_engine import ApiEngine
        provider = os.getenv('PERSIANFLOW_PROVIDER', 'openai').lower()
        default = 'gpt-4o-mini' if provider == 'openai' else 'openai/gpt-4o-mini'
        return ApiEngine(provider, model or default,
                         lambda: os.getenv(provider.upper() + '_API_KEY'),
                         config.limits.max_input_chars)
    if name == "ollama":
        return OllamaTranslationEngine(
            model=model or config.ollama.model,
            url=ollama_url or config.ollama.url,
            prompt_version=prompt_version,
            custom_prompt_file=custom_prompt_file,
            timeout_seconds=config.ollama.timeout_seconds,
            temperature=config.ollama.temperature,
            num_threads=threads or config.ollama.num_threads,
            max_input_chars=config.limits.max_input_chars,
        )
    if name == "nllb":
        nllb = config.nllb
        return CTranslate2NllbEngine(
            model_path=model or nllb.model_path,
            device=nllb.device,
            compute_type=nllb.compute_type,
            beam_size=nllb.beam_size,
            inter_threads=nllb.inter_threads,
            intra_threads=threads or nllb.intra_threads,
            max_batch_size=nllb.max_batch_size,
            max_input_chars=config.limits.max_input_chars,
            tokenizer_fallback_repo=nllb.tokenizer_fallback_repo,
        )
    return MockTranslationEngine(max_input_chars=config.limits.max_input_chars)
