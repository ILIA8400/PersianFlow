# Development Roadmap

Phases are implemented strictly one at a time; a phase is only marked done
when its acceptance criteria are met. Phases 1-4 are complete; later
phases list their planned scope and acceptance criteria.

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
- Translation cache (in-memory LRU, 8192 entries, keyed on source/target languages
  and normalized text) so duplicate lines are translated once per file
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
| Backend never binds beyond 127.0.0.1 | Done — `run_server.py` defaults to 127.0.0.1; CORS regex blocks non-extension origins |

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

**Deliverable:** `extension/` (manifest, 8 content modules, popup,
  service worker, 79 Node unit tests) and [docs/phase-4.md](phase-4.md).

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
- SQLite-backed translation cache with persistence across runs (deferred
  from Phase 2)
- Translation quality iteration (prompt versions, model choice)
- Error handling and documentation polish

**Acceptance criteria**

- Documented benchmark numbers for both engines on target hardware
- No regression in the test suite; all documentation updated
