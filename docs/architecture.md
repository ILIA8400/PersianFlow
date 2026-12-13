# Architecture

PersianFlow is a local English-to-Persian subtitle translation system. All six
development phases are implemented: translation engines, subtitle processing,
the local API, the Chrome extension, audio transcription, and an optional
persistent cache.

## Design principles

1. **Local processing.** Translation and speech recognition run on the user's
   machine. The extension loads YouTube pages and caption resources from
   YouTube, then sends caption/audio content to the local PersianFlow backend;
   it does not use a cloud translation or transcription API.
2. **CPU-friendly defaults.** NLLB INT8 and faster-whisper INT8 support
   CPU-only machines. Model choice and performance should be checked against
   the target hardware; see [model benchmarks](model-benchmarks.md).
3. **Interchangeable engines.** Translation and ASR implementations sit
   behind small interfaces and are created through factories/registries.
4. **Bounded resource use.** Upload sizes, live audio queues, subtitle
   sessions, and both cache layers have configured limits.

## High-level component map

```
CLI (backend/app/cli.py) ───────────────┐
                                        ▼
Chrome extension ── localhost REST/WS ─► FastAPI server
  ├─ timedtext / live captions             ├─ translation engine registry
  ├─ synchronized Persian overlay          ├─ ASR engine registry
  └─ tab audio capture (optional)          ├─ subtitle pipeline
                                           ├─ bounded session store
                                           └─ memory / SQLite cache
```

## Translation subsystem

The `TranslationEngine` interface is implemented by:

| Engine | Implementation | Notes |
|---|---|---|
| `ollama` | Ollama + TranslateGemma 4B | Calls a local Ollama service; Ollama manages model residency. |
| `nllb` | NLLB-200-distilled-600M via CTranslate2 | INT8 CPU inference, in-process loading, real batch translation. |
| `mock` | Deterministic mock engine | Offline demos and tests; no model download required. |

The engine factory in `backend/app/core/factory.py` and the server-side
registry in `backend/app/server/registry.py` create engines lazily. The
registry keeps one instance per engine name. NLLB can be unloaded after a
large request when `server.auto_unload` is enabled. Ollama model memory is
managed by the separate Ollama service.

### Prompts

`backend/app/core/prompts.py` provides versioned TranslateGemma prompts:

- `v1`: official TranslateGemma-style instruction format.
- `v2`: subtitle-oriented wording, concise output, and optional previous-line
  context.
- Custom prompt files: validated for required and supported placeholders.

Prompts are used by the Ollama engine. NLLB is sentence-level and ignores
context by design.

## Subtitle pipeline and cache

Files flow through the subtitle service:

1. Parse SRT/VTT into cues with integer-millisecond timestamps.
2. Group adjacent cues to provide translation context and reduce requests.
3. Translate each group once, consulting the cache first.
4. Split each group translation back across the original cues.
5. Write SRT/VTT while preserving cue order and timestamps.

The cache has two implementations behind the same `get/put` surface:

- **Memory LRU** (`TranslationCache`): fast, bounded, and used by default.
- **SQLite LRU** (`SqliteTranslationCache`): persistent across restarts,
  enabled with `cache.enabled: true`; `CacheStack` places memory in front of
  SQLite and promotes disk hits into memory.

Cache entries are scoped by an engine/configuration namespace in addition to
source language, target language, and normalized text. The namespace includes
the engine identity/configuration and fingerprints the prompt template when
the engine uses one. This prevents a result produced by one model or prompt
from being reused for another engine configuration.

## Local FastAPI backend

Run from the `backend` directory:

```bat
python scripts\run_server.py
```

The server defaults to `127.0.0.1:8000`. The launcher exposes `--host` and
`--port`; keep the default loopback host for local-only operation.

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/health` and `/health` | GET | Health and default-engine summary. |
| `/api/models` | GET | Translation engines and load state. |
| `/api/translate` | POST | Translate one text segment. |
| `/api/translate/subtitles` | POST | Translate SRT/VTT supplied as JSON or multipart file. |
| `/api/subtitles/sessions` | POST / GET | Create a bounded cue session or retrieve it by ID. |
| `/ws/subtitles` | WebSocket | Stream grouped subtitle translation progress or replay a session. |
| `/api/asr` | GET | ASR engines and load state. |
| `/api/transcribe` | POST | Transcribe WAV audio; can optionally translate the segments. |
| `/ws/transcribe` | WebSocket | Receive PCM audio frames and stream recognized/translated cues. |

Subtitle request bodies are capped by `server.max_body_bytes` (2 MiB by
default). Audio uploads are capped by `asr.max_audio_mb` (20 MiB by default).
The server keeps a bounded session store (`server.max_sessions`, default 50)
with a configurable TTL (default 6 hours).

CORS is restricted to Chrome-extension origins and localhost development
origins. This is an additional browser-origin control, not a substitute for
keeping the API bound to loopback.

## Audio transcription subsystem

The ASR interface is implemented by:

| Engine | Purpose |
|---|---|
| `whisper` | faster-whisper, `base.en` by default, INT8 CPU configuration. |
| `mock` | Offline ASR test/demo engine with deterministic voice-activity behavior. |

The audio pipeline accepts WAV files through `/api/transcribe` and live PCM
frames through `/ws/transcribe`. Input audio is normalized to 16 kHz mono.
The live path uses VAD-based chunking and bounded queues; when the queue is
full, old frames can be dropped and the client is notified through a
backpressure message. The `asr.max_chunk_seconds` and `asr.queue_frames`
settings bound in-flight audio.

## Chrome extension

The extension is Manifest V3 and has no build step.

- **Caption strategy A:** reads the YouTube watch-page player response,
  selects an English timedtext track, and parses the JSON3 cue list. This
  path can work with YouTube's CC display turned off when a timedtext track
  is available.
- **Caption strategy B:** observes rendered player captions as a fallback.
  The user must enable YouTube CC for this path.
- **Subtitle translation:** sends the collected cues to the local
  `/ws/subtitles` endpoint, displays progress, and stores/replays backend
  sessions.
- **Synchronization and display:** follows `video.currentTime`, supports
  pause/seek/playback-speed changes and SPA navigation, and renders an RTL
  overlay with configurable appearance and bilingual mode.
- **Audio mode:** with the user's toggle enabled, captures tab audio through
  `chrome.tabCapture` and an offscreen document, resamples to 16 kHz mono PCM,
  and streams it to the local `/ws/transcribe` endpoint. Recognized segments
  appear in a live RTL cue box.

The manifest declares the `storage`, `tabCapture`, and `offscreen`
permissions. It also declares host permissions for YouTube and the local
backend (`127.0.0.1` / `localhost`).

## Privacy and security boundaries

- The extension contacts YouTube to load the video page and, when available,
  its caption track. This is normal source-video/caption retrieval.
- Captured captions and audio sent for translation/transcription are sent to
  the local PersianFlow backend. No cloud translation or transcription
  provider is involved.
- The backend defaults to loopback binding. Do not override `--host` with a
  public or LAN-facing interface unless you deliberately intend to expose it
  and have added appropriate security controls.
- The NLLB model download script retrieves model assets from Hugging Face;
  Ollama downloads its model separately. Model weights and local config
  files are not committed to the repository.
- The NLLB model has a non-commercial license; TranslateGemma is governed by
  the Gemma Terms of Use. Check the original terms before commercial use.

## Tests

Backend tests use mocked model/ASR dependencies so the suite can run without
downloading large model weights. Extension tests use Node's built-in test
runner and do not require npm packages.

From `backend/`:

```bat
pip install -r requirements-dev.txt
python -m pytest tests -q
```

From the repository root:

```bat
node --test extension\tests\*.test.js
```

See [the development roadmap](development-roadmap.md) and the phase reports
for acceptance criteria and implementation history.
