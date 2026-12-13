# Architecture

This document describes the PersianFlow architecture as implemented in
Phases 1-4, plus the planned structure of the later phases so the
foundation can be judged against the whole product.

## Design principles

1. **Local-only.** Subtitle text and audio must never be sent to cloud
   services. The only network calls in the codebase target `localhost`
   (Ollama) or Hugging Face **once**, to download model weights.
2. **Cheap hardware first.** Every model-facing decision is measured on the
   target class of hardware (CPU-only, ~12 GB RAM). See
   `docs/model-benchmarks.md` for the measurements.
3. **Interchangeable engines.** Business logic depends on the
   `TranslationEngine` interface only, never on Ollama, CTranslate2, or a
   specific model.
4. **Small focused modules.** No speculative abstraction; the only interfaces
   are the ones the requirements demand (translation engines now, speech
   recognition in Phase 5).

## Components (Phase 1)

```
app/
├── cli.py              # argparse entry point, exit codes, stats
├── core/
│   ├── config.py       # layered configuration (dataclasses + JSON file)
│   ├── prompts.py      # versioned prompt templates + validation
│   ├── factory.py      # engine name -> engine instance
│   └── errors.py       # AppError -> ConfigError / EngineError -> ...
├── engines/
│   ├── base.py         # TranslationEngine ABC + input validation
│   ├── ollama_engine.py     # OllamaTranslationEngine (TranslateGemma)
│   ├── ct2_nllb_engine.py   # CTranslate2NllbEngine (NLLB-200 INT8)
│   └── mock_engine.py       # deterministic offline engine
└── utils/
    └── lang_codes.py   # ISO 639-1 <-> FLORES-200 mapping, aliases
```

### TranslationEngine contract

```python
class TranslationEngine(ABC):
    def load(self) -> None: ...        # prepare, idempotent, lazy-loadable
    def unload(self) -> None: ...      # release resources, idempotent
    def is_loaded(self) -> bool: ...
    def translate(self, text, source_language, target_language,
                  context=None) -> str: ...
    def translate_batch(self, texts, ..., contexts=None) -> list[str]: ...
    def info(self) -> dict: ...        # status for CLI/benchmark/API
```

- `translate` returns **only** the translated text (no commentary) and
  raises `ValueError` for invalid input, `EngineNotAvailableError` when the
  backend/model is unreachable, and `TranslationFailedError` for request
  failures. The error hierarchy lives in `core/errors.py` so the future API
  layer can map them to HTTP codes without engine knowledge.
- `translate_batch` has a correct default implementation (sequential);
  engines with real batching (CTranslate2) override it. Batching is the
  single largest performance lever measured so far (3.8x on 2 cores).

### Engines

**OllamaTranslationEngine** talks to a local Ollama server over HTTP
(`/api/tags` for health/model checks, `/api/generate` for translation).
Model lifecycle belongs to the Ollama server process: `load()` verifies
reachability and model presence; `unload()` only clears local readiness
(freeing weights is done via `ollama stop <model>`, exposed later as a model
management control). It renders prompts from `core/prompts.py` and sets
`temperature=0` plus an optional `num_thread` cap.

**CTranslate2NllbEngine** loads NLLB-200-distilled-600M INT8 in-process via
CTranslate2 (`device=cpu`, `compute_type=int8`, `inter_threads=1`,
configurable `intra_threads`). Heavy imports are lazy so Ollama-only users
do not pay for ctranslate2/transformers. Tokenization is explicit and
tokenizer-agnostic:

- source sequence: `[eng_Latn] <tokens> [</s>]` (FLORES-200 source code)
- target sequence: `pes_Arab` prefix supplied as `target_prefix` and stripped
  from the hypothesis before detokenization
- string tokens <-> ids conversion is done explicitly because slow
  (sentencepiece) and fast tokenizers differ across transformers versions

NLLB is sentence-level, so the `context` parameter is accepted (interface
compliance) and ignored; contextual translation is an Ollama/TranslateGemma
strength (prompt `v2`).

**MockTranslationEngine** translates a handful of known phrases and prefixes
everything else with `[mock] `, enabling full offline demos and tests
without any model.

### Prompt system

`core/prompts.py` keeps **versioned** templates in a registry:

- `v1` — the official TranslateGemma prompt from Google's prompt guide,
  including the required two blank lines before the source text.
- `v2` — same structure plus subtitle guidance (concise, preserve names and
  technical terms) and an optional `{CONTEXT_BLOCK}` for previously
  translated lines.
- custom templates load from a file and are validated: they must contain
  `{TEXT}` and may only use the known placeholders.

The active version is a config key, and the version identifier becomes part
of the Phase 2 cache key, so a prompt change can automatically invalidate
cached translations.

### Configuration

Layered: built-in defaults → optional `backend/config.json` → CLI flags.
Unknown keys are rejected loudly. Relative paths resolve against the project
root (parent of `backend/`), so the default NLLB path works regardless of
the working directory, and from any config file location. An explicitly
requested config file that does not exist is an error, not a silent default.

## Extension (Phase 4, implemented)

```
Chrome extension (MV3, no build step)                Python backend (Phase 3)
┌────────────────────────────────┐                  ┌──────────────────────┐
│ content/main.js (orchestration) │                  │ FastAPI on 127.0.0.1  │
│  ├ caption-capture.js          │  REST + WS       │  /api/health,models   │
│  │  strategy A: timedtext json3 ───────────────►  │  /api/translate       │
│  │  strategy B: DOM observer     │  VTT doc         │  /ws/subtitles        │
│  ├ video-sync.js (currentTime)  │◄─────────────── │  sessions (bounded)    │
│  ├ cue-store.js (dedupe+LRU)   │  cues+progress   │                        │
│  └ overlay.js (RTL, settings)  │                  │  subtitle pipeline +   │
│ background: badge, status      │                  │  engines (Phase 1/2)   │
│ popup: status, engine, looks   │                  └──────────────────────┘
└────────────────────────────────┘
```

- **Caption acquisition** prefers the timedtext JSON API (no player DOM,
  complete cue list, works with CC off) and falls back to a live DOM
  caption observer with four selector candidates. All YouTube-specific
  knowledge is confined to `caption-capture.js`.
- **Synchronization** reads `video.currentTime` only — an rAF loop plus
  video events select the active cue, so pause, seek, speed changes and
  SPA navigation need no special-casing; stale async jobs are invalidated
  by a per-navigation sequence number.
- **Duplicate suppression** layers a per-video `TranslationIndex` and a
  `VideoSessionCache` (videoId+engine → backend session id, LRU) on top
  of the backend's translation cache, so nothing is translated twice.
- **Overlay** renders inside the player container (survives fullscreen)
  and re-fits on resize; appearance settings sync live through
  `chrome.storage`.

## Planned architecture (Phases 5–6)

```
Audio mode inside the extension (Phase 5)      Python backend
┌────────────────────────────────────┐          ┌────────────────────┐
│ chrome.tabCapture audio chunks     │  WS PCM  │ /api/transcribe     │
│  → chunked delivery (bounded)    ───────►  │ asr/faster-whisper   │
│  → VAD-gated (optional Silero)    │  text   │  (base.en INT8 CPU)  │
│ overlay reuses Phase 4 renderer  ◄───────  │ → subtitle pipeline   │
└────────────────────────────────────┘          └────────────────────┘
```

- **Subtitle service (Phase 2):** parse SRT/VTT into `Segment(index, start,
  end, text)`, translate segments (optionally grouped for context), restore
  original boundaries and timestamps exactly, emit translated SRT/VTT.
  Long segments are split on sentence boundaries for translation and
  re-timed proportionally; timestamps are never discarded.
- **Cache service (Phase 2/6):** in-memory LRU now; SQLite keyed by
  `hash(source_text, source_lang, target_lang, model_id, prompt_version)`
  is the Phase 6 persistence upgrade. Cache hits avoid both latency and
  RAM churn on repeated segments.
- **FastAPI backend (Phase 3):** binds to `127.0.0.1` only; CORS restricted
  to the extension origin; request validation via Pydantic; size-limited
  uploads; engine lifecycle endpoints (`/api/models` with load/unload) so
  heavy models are not kept in RAM when unused.
- **Chrome extension (Phase 4):** implemented as described above; see
  [docs/phase-4.md](phase-4.md) for the module map and acceptance notes.
- **Audio mode (Phase 5):** `tabCapture` → chunked PCM over WebSocket →
  faster-whisper (`base.en`, INT8, CPU) bounded queue → translate →
  overlay. VAD (Silero) optional to skip silence. Bounded queues and
  backpressure prevent RAM exhaustion; whisper and translation models are
  never loaded at the same time on 12 GB systems without explicit control.

## Security notes

- The backend binds to localhost only and never exposes a public port.
- No shell command execution anywhere in the translation path.
- Model weights, `backend/config.json`, and env files are git-ignored.
- The Phase 4 extension requests exactly two permissions (`storage`, plus
  host permissions for youtube.com and localhost) — see the permission
  table in [extension/README.md](../extension/README.md).
