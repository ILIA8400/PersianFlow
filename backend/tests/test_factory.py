"""Tests for the engine factory."""

import pytest

from app.core.config import AppConfig
from app.core.factory import SUPPORTED_ENGINES, create_engine
from app.engines.ct2_nllb_engine import CTranslate2NllbEngine
from app.engines.mock_engine import MockTranslationEngine
from app.engines.ollama_engine import OllamaTranslationEngine


def test_supported_engines():
    assert set(SUPPORTED_ENGINES) == {"ollama", "nllb", "mock", "api"}


def test_default_engine_is_ollama():
    engine = create_engine(None, AppConfig())
    assert isinstance(engine, OllamaTranslationEngine)
    assert engine.model == "translategemma:4b"
    assert engine.url == "http://localhost:11434"
    # the raw template keeps {PLACEHOLDERS}; rendering happens per request
    assert "{TEXT}" in engine.prompt_template
    assert "professional {SOURCE_LANG} ({SOURCE_CODE})" in engine.prompt_template


def test_default_engine_from_config():
    config = AppConfig()
    config.default_engine = "nllb"
    assert isinstance(create_engine(None, config), CTranslate2NllbEngine)


def test_ollama_overrides():
    engine = create_engine("ollama", AppConfig(),
                           model="translategemma:12b",
                           ollama_url="http://127.0.0.1:11435",
                           threads=3)
    assert engine.model == "translategemma:12b"
    assert engine.url == "http://127.0.0.1:11435"
    assert engine.options == {"temperature": 0.0, "num_thread": 3}


def test_ollama_prompt_version_override():
    engine = create_engine("ollama", AppConfig(), prompt_version="v2")
    assert "on-screen subtitles" in engine.prompt_template


def test_nllb_engine_settings():
    config = AppConfig()
    config.nllb.beam_size = 5
    config.limits.max_input_chars = 900
    engine = create_engine("nllb", config)
    assert isinstance(engine, CTranslate2NllbEngine)
    assert engine.beam_size == 5
    assert engine.device == "cpu"
    assert engine.compute_type == "int8"
    assert engine.max_input_chars == 900
    assert engine.tokenizer_fallback_repo == "facebook/nllb-200-distilled-600M"


def test_nllb_model_override():
    config = AppConfig()
    engine = create_engine("nllb", config, model="models/other-nllb")
    assert engine.model_path.as_posix() == "models/other-nllb"


def test_mock_engine():
    engine = create_engine("mock", AppConfig())
    assert isinstance(engine, MockTranslationEngine)
    assert engine.max_input_chars == 5000


def test_unknown_engine():
    with pytest.raises(ValueError, match="unknown engine 'google'"):
        create_engine("google", AppConfig())


def test_invalid_threads():
    with pytest.raises(ValueError, match="threads must be >= 1"):
        create_engine("mock", AppConfig(), threads=0)
