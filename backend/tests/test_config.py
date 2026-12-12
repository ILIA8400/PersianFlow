"""Tests for layered configuration loading."""

import json

import pytest

from app.core.config import AppConfig, load_config
from app.core.errors import ConfigError


def test_defaults_when_no_config_file(monkeypatch, tmp_path):
    monkeypatch.setattr("app.core.config.DEFAULT_CONFIG_PATH",
                        tmp_path / "missing.json")
    config = load_config()
    assert config.default_engine == "ollama"
    assert config.source_language == "en"
    assert config.target_language == "fa"
    assert config.prompt_version == "v1"
    assert config.ollama.model == "translategemma:4b"
    assert config.ollama.url == "http://localhost:11434"
    assert config.nllb.compute_type == "int8"
    assert config.nllb.device == "cpu"
    assert config.nllb.tokenizer_fallback_repo == "facebook/nllb-200-distilled-600M"
    assert config.limits.max_input_chars == 5000
    assert config.limits.batch_size == 16


def test_explicit_missing_path_errors():
    with pytest.raises(ConfigError, match="not found"):
        load_config("/definitely/not/here/config.json")


def _write_config(tmp_path, payload):
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(exist_ok=True)
    config_path = backend_dir / "config.json"
    config_path.write_text(json.dumps(payload), encoding="utf-8")
    return config_path


def test_load_full_config(tmp_path):
    config_path = _write_config(tmp_path, {
        "default_engine": "nllb",
        "source_language": "en",
        "target_language": "fa",
        "prompt_version": "v2",
        "ollama": {"model": "translategemma:12b",
                   "url": "http://127.0.0.1:11434"},
        "nllb": {"model_path": "models/custom-nllb", "beam_size": 4},
        "limits": {"max_input_chars": 1000, "batch_size": 8},
    })
    config = load_config(str(config_path))
    assert config.default_engine == "nllb"
    assert config.prompt_version == "v2"
    assert config.ollama.model == "translategemma:12b"
    assert config.ollama.url == "http://127.0.0.1:11434"
    # defaults inside a section survive a partial override
    assert config.ollama.timeout_seconds == 300.0
    assert config.nllb.beam_size == 4
    assert config.nllb.compute_type == "int8"
    assert config.limits.max_input_chars == 1000
    assert config.limits.batch_size == 8


def test_relative_paths_resolved_against_project_root(tmp_path):
    config_path = _write_config(tmp_path, {
        "nllb": {"model_path": "models/nllb-200-distilled-600M-ct2-int8"},
        "custom_prompt_file": "prompts/custom.txt",
    })
    config = load_config(str(config_path))
    # backend/config.json -> parents[1] is the project root (tmp_path)
    assert config.nllb.model_path == str(tmp_path / "models" / "nllb-200-distilled-600M-ct2-int8")
    assert config.custom_prompt_file == str(tmp_path / "prompts" / "custom.txt")


def test_absolute_model_path_preserved(tmp_path):
    absolute = str(tmp_path / "elsewhere" / "model")
    config_path = _write_config(tmp_path, {"nllb": {"model_path": absolute}})
    config = load_config(str(config_path))
    assert config.nllb.model_path == absolute


def test_unknown_top_level_key(tmp_path):
    config_path = _write_config(tmp_path, {"bogus": 1})
    with pytest.raises(ConfigError, match="unknown config key: 'bogus'"):
        load_config(str(config_path))


def test_unknown_section_key(tmp_path):
    config_path = _write_config(tmp_path, {"ollama": {"bogus": 1}})
    with pytest.raises(ConfigError, match="'ollama.bogus'"):
        load_config(str(config_path))


def test_section_must_be_object(tmp_path):
    config_path = _write_config(tmp_path, {"ollama": [1, 2]})
    with pytest.raises(ConfigError, match="must be a JSON object"):
        load_config(str(config_path))


def test_root_must_be_object(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ConfigError, match="JSON object"):
        load_config(str(config_path))


def test_invalid_json(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="cannot read config file"):
        load_config(str(config_path))


def test_appconfig_is_plain_dataclass():
    config = AppConfig()
    assert config.default_engine == "ollama"
