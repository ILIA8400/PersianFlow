"""Application configuration.

Configuration is layered:

1. Built-in defaults (the dataclasses below).
2. Optional JSON config file (``backend/config.json`` or ``--config PATH``).
   Copy ``config.example.json`` to start from a full example.
3. CLI flag overrides (see ``app.cli``).

Relative paths inside the config file are resolved against the parent of the
``backend`` directory, so a path like ``models/nllb-200-distilled-600M-ct2-int8``
points at ``YoutubePersianTranslator/models/...`` regardless of where the
backend is run from.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "backend" / "config.json"


@dataclass
class OllamaSettings:
    """Ollama server settings (primary engine: TranslateGemma)."""

    url: str = "http://localhost:11434"
    model: str = "translategemma:4b"
    timeout_seconds: float = 300.0
    temperature: float = 0.0
    num_threads: Optional[int] = None


@dataclass
class NllbSettings:
    """NLLB / CTranslate2 settings (alternative engine, INT8 on CPU)."""

    model_path: str = "models/nllb-200-distilled-600M-ct2-int8"
    device: str = "cpu"
    compute_type: str = "int8"
    beam_size: int = 2
    inter_threads: int = 1
    intra_threads: Optional[int] = None
    max_batch_size: int = 16
    tokenizer_fallback_repo: str = "facebook/nllb-200-distilled-600M"


@dataclass
class LimitsSettings:
    """Request limits shared by all engines (spec sections 4 and 14)."""

    max_input_chars: int = 5000
    batch_size: int = 16


@dataclass
class ServerSettings:
    """Local FastAPI server settings (Phase 3).

    The server binds to localhost only; these knobs keep memory bounded
    (upload cap, session cap/TTL) and optionally free engine RAM after
    large subtitle batches.
    """

    host: str = "127.0.0.1"
    port: int = 8000
    max_body_bytes: int = 2 * 1024 * 1024     # subtitle upload cap (2 MB)
    max_sessions: int = 50                    # stored translated cue sets
    session_ttl_seconds: int = 6 * 3600       # session expiry
    auto_unload: bool = False                  # free NLLB RAM after big batches


@dataclass
class AsrSettings:
    """Audio mode settings (Phase 5: faster-whisper ASR).

    ``whisper_model`` accepts any faster-whisper size (base.en, small.en,
    ...). Audio-specific bounds (upload cap, max speech chunk) keep memory
    predictable during long playback, mirroring the subtitle caps.
    """

    engine: str = "whisper"                 # whisper | mock
    whisper_model: str = "base.en"
    model_dir: str = "models/whisper"       # where weights are downloaded
    device: str = "cpu"
    compute_type: str = "int8"
    beam_size: int = 1
    cpu_threads: int = 2
    vad_filter: bool = True                  # Silero VAD inside faster-whisper
    max_chunk_seconds: float = 12.0          # longest speech chunk buffered
    max_audio_mb: int = 20                   # WAV upload cap for /api/transcribe
    queue_frames: int = 64                   # bounded PCM frames per WS session


@dataclass
class CacheSettings:
    """Persistent translation cache settings (Phase 6).

    When enabled, the in-memory LRU is backed by an SQLite store that
    survives restarts; entries are looked up by the same (source, target,
    normalized text) key used by the in-memory cache.
    """

    enabled: bool = False                    # opt-in: default stays in-memory
    sqlite_path: str = "backend/cache/translation-cache.sqlite"
    max_entries: int = 65536                 # rows kept after compaction


@dataclass
class AppConfig:
    default_engine: str = "ollama"
    source_language: str = "en"
    target_language: str = "fa"
    prompt_version: str = "v1"
    custom_prompt_file: Optional[str] = None
    ollama: OllamaSettings = field(default_factory=OllamaSettings)
    nllb: NllbSettings = field(default_factory=NllbSettings)
    limits: LimitsSettings = field(default_factory=LimitsSettings)
    server: ServerSettings = field(default_factory=ServerSettings)
    asr: AsrSettings = field(default_factory=AsrSettings)
    cache: CacheSettings = field(default_factory=CacheSettings)


def load_config(path: Optional[str] = None) -> AppConfig:
    """Load configuration from ``path`` (or the default location) over defaults."""
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        if path:
            # An explicitly requested config file must exist; a typo in
            # --config must not silently fall back to defaults.
            raise ConfigError(f"config file not found: {config_path}")
        config = AppConfig()
    else:
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"cannot read config file {config_path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError(f"config file {config_path} must contain a JSON object")

        config = AppConfig()
        for key, value in raw.items():
            if key in {"ollama", "nllb", "limits", "server", "asr", "cache"}:
                _merge_section(key, getattr(config, key), value)
            elif hasattr(config, key):
                setattr(config, key, value)
            else:
                raise ConfigError(f"unknown config key: '{key}'")

    # Resolve relative paths against the project root (parent of backend/).
    # This also applies to built-in defaults, so the default NLLB model path
    # points at <project root>/models/... regardless of the working directory.
    if config.nllb.model_path:
        config.nllb.model_path = str(_resolve(config.nllb.model_path, config_path))
    if config.asr.model_dir:
        config.asr.model_dir = str(_resolve(config.asr.model_dir, config_path))
    if config.cache.sqlite_path:
        config.cache.sqlite_path = str(_resolve(config.cache.sqlite_path,
                                                config_path))
    if config.custom_prompt_file:
        config.custom_prompt_file = str(_resolve(config.custom_prompt_file, config_path))
    return config


def _merge_section(name: str, section, values) -> None:
    if not isinstance(values, dict):
        raise ConfigError(f"config key '{name}' must be a JSON object")
    for key, value in values.items():
        if hasattr(section, key):
            setattr(section, key, value)
        else:
            raise ConfigError(f"unknown config key: '{name}.{key}'")


def _resolve(value: str, config_path: Path) -> Path:
    """Resolve ``value`` relative to the project root when it is relative."""
    path = Path(value)
    if not path.is_absolute():
        # backend/config.json -> parents[1] is the project root
        path = config_path.resolve().parents[1] / path
    return path
