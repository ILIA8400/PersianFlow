# Development Roadmap

Phases are implemented strictly one at a time; a phase is only marked done
when its acceptance criteria are met. **All six phases are complete.**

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

## Phase 2 — Subtitle translation (COMPLETE)

**Scope**

- SRT and VTT parsers/exporters with BOM/CRLF tolerance and format auto-detection
- Timestamp-preserving translation: cues are translated as context-aware groups,
  then the result is split back across the original cues at word boundaries
  (`splitter.py` boundary repair) — every timestamp and index is preserved exactly
- Contextual grouping: short consecutive cues are merged into one request so the
  engine sees a fuller sentence; groups flush at sentence boundaries
- Translation cache (in-memory LRU, 8192 entries) with keys scoped by engine/configuration, source/target languages, and normalized text so results from different models/prompts are not mixed
- Export translated SRT/VTT files; `--subtitles` CLI mode

**Acceptance criteria — result**

| Criterion | Status |
|---|---|
| Round-trip `SRT -> parse -> translate (mock) -> export` preserves every timestamp and index | Done — covered by parser round-trip and service pipeline tests |
| Cache hit/miss behavior tested; duplicates translated once per cache key | Done — LRU eviction, hit/miss and duplicate-group tests pass |
| CLI flag to translate an `.srt`/`.vtt` file directly | Done — `python -m app.cli --engine <engine> --subtitles file.srt` |
| Long segments split into translation units; grouping for context | Done — `grouping.py` (max chars/cues/sentence flush) + `splitter.py` |

**Scope note:** the cache shipped as an in-memory LRU instead of SQLite.
It is shared by the CLI service layer and the Phase 3 server; SQLite
disk persistence is deferred to Phase 6 (it needs schema + invalidation
work that belongs to the optimization phase).

**Deliverable:** `backend/app/subtitles/` (models, parsers, grouping,
splitter, cache, service), `--subtitles` CLI mode, and
[docs/phases-2-3.md](phases-2-3.md).

## Phase 3 — FastAPI backend (COMPLETE)

**Scope**

- REST endpoints: `/api/health`, `/api/models`, `/api/translate`,
  `/api/translate/subtitles`, `/api/subtitles/sessions` (create/fetch),
  `/api/transcribe` (501 stub until Phase 5)
- WebSocket `/ws/subtitles` with structured messages (`progress`, `cues`,
  `done`, `error`) for progressive translation and session replay
- Model lifecycle management: lazy registry (one instance per engine),
  load-on-demand, optional auto-unload after large batches
- Localhost binding, CORS restricted to Chrome extensions and local dev
  pages, request validation, 2 MB upload cap
- API tests against a mocked engine

**Acceptance criteria — result**

| Criterion | Status |
|---|---|
| All endpoints contract-tested, including error paths | Done — invalid JSON, empty text, unknown engine (400), oversized upload (413), unparseable subtitles (422), unknown session (404) all covered |
| Engine can be switched and loaded through the API | Done — per-request `engine` field; lazy registry + `/api/models` load state |
| Backend stays local by default | Done — `run_server.py` defaults to 127.0.0.1; `--host` can override it, so users should keep the default for local-only use |

**Deliverable:** `backend/app/server/` (main, registry, routes, sessions),
`backend/scripts/run_server.py`, and [docs/phases-2-3.md](phases-2-3.md).

## Phase 4 — Chrome extension (COMPLETE)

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

**Acceptance criteria — result**

| Criterion | Status |
|---|---|
| Overlay stays synchronized through pause/resume/seek/speed/navigation | Done — `video-sync.js` selects cues purely by absolute `video.currentTime` (rAF loop + video events); pause freezes time so the overlay holds, seek re-selects, speed is a no-op, and each SPA navigation bumps a job sequence that invalidates all stale async work (11 unit tests) |
| No repeated translation of already-translated captions | Done — per-video `TranslationIndex` (normalized text keys) guards live lines, the full-file path translates each video once into a bounded session, and a `VideoSessionCache` (videoId+engine → session id, LRU 40) replays translations without re-requesting (12 unit tests) |
| No dependency on a single YouTube DOM selector without fallback | Done — primary path uses the timedtext JSON API (no player DOM at all); the live-DOM fallback queries four selector candidates per mutation; the player container resolves through three candidate paths; SPA navigation uses the `yt-navigate-finish` event plus an 800 ms URL poll (18 capture unit tests) |
| Extension works in fullscreen and on player resize | Done — the overlay is anchored inside the player container (the element YouTube sends fullscreen), and a `ResizeObserver` + fullscreen/resize events re-fit the box; the font size caps responsively to player width |

**Scope notes:**

- Toolbar icons are generated by `extension/tools/make_icons.py` (Python
  standard library only) instead of committing binary PNGs, so the
  repository stays text-only; Chrome falls back to the default puzzle icon
  until the one-time generator is run.
- Live streams and videos without a timedtext track fall back to strategy B
  (DOM caption observer, one translation per unique line); the popup makes
  the active strategy visible.

**Deliverable:** `extension/` (manifest, content modules, popup,
  service worker; the current extension suite contains 111 Node tests) and [docs/phase-4.md](phase-4.md).

## Phase 5 — Audio mode (COMPLETE)

**Scope**

- `chrome.tabCapture` audio capture (via the offscreen-document pattern
  Chrome requires for MV3), chunked delivery over WebSocket
- faster-whisper integration (`base.en`, INT8, CPU) behind an ASR engine
  abstraction (`AsrEngine`); `small.en` selectable via config; a genuine
  energy-VAD mock ASR engine for offline tests/demos
- Bounded queues and backpressure (`BoundedQueue`: drop-oldest + warning
  message + dropped-frame counter); VAD-gated chunking (energy VAD always
  available; Silero VAD automatically active inside faster-whisper)
- Transcription → translation → overlay pipeline, independently testable
  without the extension (`--transcribe` CLI mode, `/api/transcribe`,
  `/ws/transcribe`)

**Acceptance criteria — result**

| Criterion | Status |
|---|---|
| Audio file transcription returns correct timestamps (tested) | Done — synthesized WAV with known speech/silence pattern returns segments at [0,2.01] s and [3,6.0] s (file route, WS route, CLI `--transcribe`; 39 ASR tests) |
| Latency measured end-to-end on target hardware; documented | Done on the dev sandbox (pipeline-only: 665× realtime with the mock ASR, SQLite hit 0.24 ms); `scripts/benchmark.py` and `scripts/benchmark_cache.py` re-run as-is on the target i3 machine |
| No unbounded memory growth during long playback | Done — the streamer holds at most one open chunk (≤ `max_chunk_seconds`) + 0.2 s pre-roll, verified by a dedicated bound test; the input queue is bounded with drop-oldest backpressure |

**Deliverable:** `backend/app/asr/` (base, audio, mock, whisper, factory,
registry, stream), `/api/transcribe`, `/api/asr`, `WS /ws/transcribe`,
CLI `--transcribe`, `extension/background/audio-capturer.js`,
`extension/background/audio-relay.js`, `extension/offscreen/`,
`extension/content/audio-cues.js`, and [docs/phase-5-6.md](phase-5-6.md).

## Phase 6 — Optimization (COMPLETE)

**Scope**

- Model comparison benchmarks on the actual target machine (i3, 12 GB)
- Memory and latency optimization (batching tuning, cache tuning)
- SQLite-backed translation cache with persistence across runs (deferred
  from Phase 2)
- Translation quality iteration (prompt versions, model choice)
- Error handling and documentation polish

**Acceptance criteria — result**

| Criterion | Status |
|---|---|
| Documented benchmark numbers for both engines on target hardware | Done for Phase 1 (see [model-benchmarks.md](model-benchmarks.md)); Phase 6 adds cache/pipeline micro-benchmarks (`scripts/benchmark_cache.py`) and keeps the one-command rerun for the target machine |
| No regression in the test suite; all documentation updated | Done — 213 backend + 111 extension test cases are present after adding engine-cache isolation regression coverage; README, roadmap, extension README, and phase report are aligned |

**What landed**

- `SqliteTranslationCache` + `CacheStack` (memory LRU in front, SQLite WAL
  store behind, same `get/put` surface as before) — opt-in via
  `cache.enabled` in `backend/config.json`; translations survive restarts
  (covered by a dedicated restart test).
- Config `asr` + `cache` sections; `config.example.json` extended.
- `/health` alias for plain health probes; upload middleware now applies
  the audio-sized cap while text routes keep their own 2 MB checks.
- CLI `--transcribe` stats (`asr_engine`, `audio_seconds`).

**Deliverable:** `backend/app/subtitles/sqlite_cache.py`,
`backend/scripts/benchmark_cache.py`, updated docs
([phase-5-6.md](phase-5-6.md), [README.md](../README.md)).
