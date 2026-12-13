# Phases 2 & 3 Report — Subtitle Pipeline and Local Server

Date: 2026-12-13
Status: implemented; 156 automated tests pass (all AI backends mocked).
Phase 4 (Chrome extension) is the next planned step.

## 1. Goal

Turn the Phase 1 translation core into a real subtitle translator:

- **Phase 2** — parse SRT/VTT files, translate them with full sentence
  context, and write translated files back with **exactly** the original
  timestamps (never re-timed, never dropped).
- **Phase 3** — expose the pipeline over a **local-only** FastAPI server so
  the Phase 4 Chrome extension can translate captions without leaving the
  machine.

## 2. What was built

| Component | Role |
|---|---|
| `app/subtitles/models.py` | `SubtitleCue` dataclass — integer-millisecond timings that the pipeline never modifies |
| `app/subtitles/parsers.py` | Strict SRT/WebVTT parsing, BOM/CRLF tolerance, format auto-detection, lossless SRT/VTT writers |
| `app/subtitles/grouping.py` | Context-aware grouping: consecutive cues merged into one request (≤420 chars / ≤10 cues), flushed early at sentence boundaries, empty cues skipped |
| `app/subtitles/splitter.py` | Boundary repair: one group translation is split back across its cues proportionally to their original text length, at word boundaries — re-joining the parts reproduces the full translation, no words lost, at least one word per cue |
| `app/subtitles/cache.py` | Thread-safe in-memory LRU translation cache (8192 entries) keyed on (source, target, normalized text); duplicate lines translate once |
| `app/subtitles/service.py` | The pipeline: `prepare -> translate each group once -> assemble`; optional parallel workers (results stay in order); returns per-run stats |
| `app/server/registry.py` | Lazy, thread-safe engine registry; optional auto-unload of the in-process NLLB model after large batches (`server.auto_unload`) |
| `app/server/routes.py` | REST + WebSocket routes (see §3); per-request engine selection; cache and latency in every response |
| `app/server/sessions.py` | Bounded in-memory session store (50 sessions, 6 h TTL) so the extension can upload once and fetch by id |
| `app/server/main.py` | FastAPI app factory: localhost-only CORS (Chrome extensions + local dev pages), 2 MB upload middleware, dependency-free config load |
| `scripts/run_server.py` | One-command server launcher: `--host` (default 127.0.0.1), `--port`, `--config`, `--engine` |
| CLI `--subtitles` mode | `python -m app.cli --engine <engine> --subtitles file.srt` — auto-detects format, preserves timestamps, prints stats with `--show-stats` |

## 3. Server API

All endpoints bind to `127.0.0.1` only. No request ever leaves the machine.

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/health` | GET | liveness + configured default engine |
| `/api/models` | GET | engine list with load state and descriptions |
| `/api/translate` | POST | one text -> `{translation, engine, cached, latency_ms}` |
| `/api/translate/subtitles` | POST | JSON `{content, format}` or multipart `file` -> translated SRT/VTT + cues + stats |
| `/api/subtitles/sessions` | POST | store a cue set -> `{session_id}` |
| `/api/subtitles/sessions/{id}` | GET | fetch stored cues (for the extension content script) |
| `/ws/subtitles` | WS | progressive translation: `progress` -> `cues` -> `done` (with `session_id`), or replay an existing session |
| `/api/transcribe` | POST | 501 stub — voice mode arrives in Phase 5 |

WebSocket example (mock engine):

```
→ {"content": "1\n00:00:01,000 --> 00:00:03,000\nHello world\n", "format": "srt"}
← {"type": "progress", "done": 0, "total": 1}
← {"type": "progress", "done": 1, "total": 1}
← {"type": "cues", "cues": [{"index": 1, "start_ms": 1000, "end_ms": 3000, "text": "سلام دنیا"}]}
← {"type": "done", "count": 1, "session_id": "8f2c9c1a4b7d"}
```

## 4. Design guarantees

- **Timestamps are sacred.** Timings are parsed to integer milliseconds and
  written back at the same precision. The pipeline never re-times a cue; the
  test suite round-trips SRT and VTT through parse -> translate -> write and
  compares timings exactly.
- **No words lost.** The splitter guarantees that re-joining the per-cue
  parts reproduces the group translation exactly; every cue receives at
  least one word when the translation is long enough.
- **Fewer, smarter requests.** Grouping joins short cues into fuller
  sentences (better Persian quality from every engine) and the cache skips
  duplicate lines — a typical subtitle file needs far fewer engine calls
  than it has cues.
- **Bounded memory.** Uploads are capped (2 MB), sessions are capped (50 /
  6 h TTL), the cache is capped (LRU), and `server.auto_unload = true`
  frees the in-process NLLB model after each large batch.
- **Local only.** The server binds to 127.0.0.1, CORS accepts only Chrome
  extensions and localhost dev pages, and every route returns structured
  errors (400/404/413/422/503) instead of tracebacks.

## 5. Test results

```
python -m pytest tests -q
156 passed
```

- Phase 1 suite (engines, prompts, config, CLI, benchmark integration): 121
- Phase 2 suite (parsers, grouping, splitter, cache, service pipeline): 21
- Phase 3 suite (REST contract incl. error paths, WebSocket progress and
  session replay, 501 stub): 14

All tests run offline with the mock engine — no model download, no network.

## 6. Known limitations

- The translation cache is in-memory; it resets on server restart. SQLite
  persistence is planned for Phase 6 (see the roadmap).
- The splitter distributes words proportionally by character count; for
  extreme group sizes the cue text may not align with natural sentence
  boundaries inside the group (the full translation is still lossless).
- The `/api/transcribe` endpoint is a 501 stub until Phase 5 (voice mode).

## 7. Next step

Phase 4 — the Chrome extension (Manifest V3): capture YouTube captions, send
them to `/ws/subtitles`, and render an RTL Persian overlay synchronized
with the player. The server API above is the contract the extension will
be built against.
