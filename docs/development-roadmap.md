# Development Roadmap

Phases are implemented strictly one at a time; a phase is only marked done
when its acceptance criteria are met. Phase 1 is complete; later phases list
their planned scope and acceptance criteria.

## Phase 1 — Local translation engine (COMPLETE)

**Scope**

- Python project structure and configuration
- Abstract `TranslationEngine` interface with a shared error hierarchy
- `OllamaTranslationEngine` (TranslateGemma 4B, official prompt format)
- `CTranslate2NllbEngine` (NLLB-200-distilled-600M, INT8, CPU)
- `MockTranslationEngine` for offline tests/demos
- Versioned + configurable prompts (`v1`, `v2`, custom files)
- CLI: single text, file mode, interactive mode, stats, exit codes
- Benchmark script measuring load time, RAM, avg/p50/p95 latency, throughput
- Model download script (pre-converted NLLB CT2 INT8) and conversion script
- Unit/integration tests with all AI backends mocked

**Acceptance criteria — result**

| Criterion | Status |
|---|---|
| Working local CLI translating English text into Persian | Done — both real engines verified (`سلام دنیا`, full sentences) |
| Engines interchangeable behind one interface | Done — factory + ABC, 115 tests pass |
| Model RAM and CPU inference speed measured, not assumed | Done — NLLB INT8 measured; TranslateGemma requirements documented (needs ~8 GB RAM, benchmark command provided for the target machine) |
| No model weights committed to the repository | Done — `.gitignore` covers weights; only a 601 MB local download, excluded from git |
| Tests pass without any model installed | Done — all 115 tests use mocked engines |

**Deliverable:** a working local CLI application that translates English
text into Persian (`backend/app/cli.py`), plus
[docs/model-benchmarks.md](model-benchmarks.md).

## Phase 2 — Subtitle translation

**Scope**

- SRT and VTT parsers/exporters
- Timestamp-preserving translation (segment boundaries restored exactly)
- Splitting long segments into translation units; grouping for context
- SQLite translation cache keyed on (text, langs, model, prompt version)
- Export translated SRT/VTT files

**Acceptance criteria**

- Round-trip `SRT -> parse -> translate (mock) -> export` preserves every
  timestamp and index
- Cache hit test, miss test, and cache-invalidation on model/prompt change
- CLI flag to translate an `.srt`/`.vtt` file directly
- Duplicate segments translated exactly once per cache key

## Phase 3 — FastAPI backend

**Scope**

- REST endpoints: `/api/health`, `/api/models`, `/api/translate`,
  `/api/translate/subtitles`, `/api/transcribe` (stub until Phase 5)
- WebSocket `/ws/subtitles` with structured messages (request id, segment
  id, original/translated text, timestamps, status) and error envelopes
- Model lifecycle management (load/unload without process restart)
- Localhost binding, CORS for the extension origin, request validation,
  upload size limits
- API tests against a mocked engine

**Acceptance criteria**

- All endpoints contract-tested, including error paths (model unavailable,
  backend unavailable, invalid payloads)
- Engine can be switched and (un)loaded through the API
- Backend never binds beyond 127.0.0.1

## Phase 4 — Chrome extension

**Scope**

- Manifest V3 extension: background service worker, content script, popup
- YouTube page/video navigation detection; caption availability detection
- Caption capture with YouTube DOM logic isolated in one module + fallback
- Communication with the local backend; duplicate caption suppression
- RTL Persian overlay with appearance settings (font, size, color,
  opacity, offset, bilingual mode)
- Seek/pause/speed-change/navigation handling using `video.currentTime`
- Popup UI with clear status communication (backend down, no captions,
  model not loaded, ...)

**Acceptance criteria**

- Overlay stays synchronized through pause/resume/seek/speed/navigation
- No repeated translation of already-translated captions
- No dependency on a single YouTube DOM selector without fallback
- Extension works in fullscreen and on player resize

## Phase 5 — Audio mode

**Scope**

- `chrome.tabCapture` audio capture, chunked delivery over WebSocket
- faster-whisper integration (`base.en`, INT8, CPU) behind an ASR engine
  abstraction; optional `small.en` evaluation
- Bounded queues and backpressure; VAD-gated chunking (Silero optional)
- Transcription → translation → overlay pipeline, independently testable
  without the extension

**Acceptance criteria**

- Audio file transcription returns correct timestamps (tested)
- Latency measured end-to-end on target hardware; documented
- No unbounded memory growth during long playback

## Phase 6 — Optimization

**Scope**

- Model comparison benchmarks on the actual target machine (i3, 12 GB)
- Memory and latency optimization (batching tuning, cache tuning)
- Translation quality iteration (prompt versions, model choice)
- Error handling and documentation polish

**Acceptance criteria**

- Documented benchmark numbers for both engines on target hardware
- No regression in the test suite; all documentation updated
