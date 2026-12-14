# Phase 5 & 6 Report — Audio Mode and Optimization

Phase 5 adds live audio subtitling: capture the tab's audio, transcribe it
locally with faster-whisper (INT8, CPU), translate, and overlay Persian —
for videos that have no captions at all. Phase 6 closes the optimization
backlog: a persistent SQLite translation cache and benchmark coverage.

Everything is offline-testable: the ASR side ships a **mock engine that
runs a genuine energy VAD** over the PCM, so timestamps are deterministic
and verified without any model download.

## 1. Architecture

```
┌──────────────────── Phase 5: audio pipeline ────────────────────────┐
│                                                                      │
│  Chrome (extension)                          Local backend (127.0.0.1)│
│  ─────────────────────                       ──────────────────────   │
│  popup toggle ─► service worker                                         │
│        │  (chrome.offscreen + tabCapture                                 │
│         │  stream id; MV3 cannot hold audio)                             │
│        ▼                                                                 │
│  offscreen document                                                     │
│    Capturer: getUserMedia(tab) → AudioContext@16k                       │
│      → ScriptProcessor → int16 PCM                                      │
│      → WebSocket ws://127.0.0.1:8000/ws/transcribe ─────────┐          │
│                                                              │          │
│                                          BoundedQueue (drop-oldest,     │
│                                          backpressure warnings) ◄──────┤          │
│                                          VADChunker (energy VAD +       │
│                                          hangover, max_chunk cap)      │          │
│                                          AsrStreamSession ──► ASR engine│          │
│                                                    │ whisper (faster-  │          │
│                                                    │ whisper, INT8,   │          │
│                                                    │ Silero VAD) or    │          │
│                                                    │ mock (energy VAD)│          │
│                                                    ▼                  │          │
│                                          translation engine + cache     │          │
│                                                    │                  │          │
│  segment JSON ◄──────────────────── {"type":"segment", start, end, ────┘          │
│  service worker ─► tabs.sendMessage      text, translation}                        │
│  content script: audio-cues.js renders the RTL live cue box                       │
│                                                                      │
│  File mode (no browser needed):                                        │
│    CLI: python -m app.cli --engine mock --asr mock --transcribe a.wav │
│    REST: POST /api/transcribe (multipart WAV or JSON wav_base64)     │
└──────────────────────────────────────────────────────────────────────┘

┌──────────────────── Phase 6: persistent cache ─────────────────────┐
│  CacheStack = memory LRU (8192) in front of SQLite (WAL)             │
│  get: memory → SQLite (promote on hit)                                │
│  put: both layers                                                     │
│  opt-in via backend/config.json: {"cache": {"enabled": true}}         │
└──────────────────────────────────────────────────────────────────────┘
```

## 2. Backend: ASR subsystem (`backend/app/asr/`)

| Module | Responsibility |
|---|---|
| `base.py` | `AsrEngine` ABC (`load/unload/is_loaded/transcribe`), `AsrSegment` (validated start/end/text), `AsrNotAvailableError`/`AsrFailedError` |
| `audio.py` | WAV decode (any rate/channels → 16 kHz mono float32), int16↔float32, linear resample, RMS |
| `mock_engine.py` | offline mock ASR — real energy VAD (RMS threshold + 360 ms hangover) so segment times are deterministic; splits runs over 30 s |
| `whisper_engine.py` | faster-whisper (`base.en` default, `small.en` selectable), INT8 CPU, lazy import; `vad_filter=True` enables Silero inside the model |
| `factory.py` / `registry.py` | name→engine map + thread-safe lazy registry (mirrors the translation side) |
| `stream.py` | `VADChunker` (bounded live chunking), `AsrStreamSession`, `BoundedQueue` (drop-oldest backpressure) |

Memory bound (the acceptance criterion): the streamer holds at most one
open speech chunk (`asr.max_chunk_seconds`, default 12 s) plus a 0.2 s
pre-roll ring — regardless of how long playback runs. Closed chunks are
transcribed immediately and released. A dedicated test feeds minutes of
speech and asserts the peak stays under the bound.

## 3. Server endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/asr` | GET | ASR engines with load state |
| `/api/transcribe` | POST | WAV file (multipart or base64 JSON) → timestamped segments; optional `translate` adds Persian per segment |
| `/ws/transcribe` | WebSocket | live PCM in (int16 LE, any declared rate/channels) → `started`/`segment`/`backpressure`/`done` JSON out |
| `/health` | GET | alias of `/api/health` for plain probes |

Streaming protocol:

```
C→S  {"type":"start","asr":"whisper","sample_rate":48000,"channels":2,
      "translate":true,"engine":"nllb"}
S→C  {"type":"started","asr":"whisper","queue_frames":64,...}
C→S  <binary int16 PCM frames>
S→C  {"type":"segment","start":12.4,"end":14.1,"text":"...","translation":"..."}
S→C  {"type":"backpressure","dropped":3}          (only when frames dropped)
C→S  {"type":"stop"}
S→C  {"type":"done","segments":9,"chunks":6,"audio_seconds":41.2,"dropped_frames":0}
```

Backpressure policy: the receiver task never blocks on transcription; a
bounded queue (config `asr.queue_frames`, default 64) absorbs bursts and
drops the oldest frame when full, reporting each drop. The integration
test feeds audio faster than a deliberately slowed ASR and asserts drops
are counted and reported rather than queued.

## 4. Extension (Phase 5 side)

| File | Runs in | Role |
|---|---|---|
| `background/audio-capturer.js` | offscreen doc | tab audio → 16 kHz mono int16 PCM → WS; segment/backpressure callbacks |
| `background/audio-relay.js` | service worker | offscreen lifecycle, `tabCapture` stream id, per-tab state in `storage.session`, cue routing to the content script |
| `offscreen/offscreen.html/js` | offscreen doc | hosts the capturer; the MV3-documented pattern (SWs cannot keep audio graphs alive) |
| `content/audio-cues.js` | content script | live RTL cue box with its own timers (never touches the subtitle overlay path), bilingual mode, bounded to one live timer |
| `popup/popup.html/js` | popup | Audio mode toggle + status line (Off / On — transcribing / backend busy) |

Manifest: `tabCapture` + `offscreen` permissions added; version 0.5.0;
`content/audio-cues.js` joined the content script list.

## 5. Phase 6 — persistent translation cache

- `SqliteTranslationCache`: one row per engine/configuration namespace,
  source/target language pair, and normalized text; WAL journaling; LRU
  eviction at `cache.max_entries` (default 65536 rows).
- `CacheStack` composes memory-in-front (fast hits, promotion on SQLite
  hit) and drops into `app.state.service_cache` — zero route changes.
- Opt-in (`cache.enabled` default **false**, so default behavior is
  unchanged); config example documents the knobs.
- Restart test: translate once, rebuild the whole FastAPI app (simulated
  process restart), translate again — second response has
  `"cached": true` from disk.

## 6. Measured numbers (dev sandbox; rerun on the target i3 for finals)

```
== translation cache (200 ops) ==
  memory LRU hit                        0.001 ms/op
  SQLite hit (incl. LRU touch write)    0.237 ms/op
  SQLite put (insert)                   0.146 ms/op

== streaming VAD chunking + mock ASR ==
  28.0 s audio processed in 0.042 s wall → 665x realtime (pipeline-only
  overhead; the real bottleneck is the Whisper model on target hardware)
  memory bound held: buffered peak <= 12.4 s by design
```

On the target machine, rerun: `python scripts/benchmark.py --engine nllb`
(Phase 1 methodology) and `python scripts/benchmark_cache.py`. With
`base.en` INT8 on CPU, faster-whisper's own docs and Phase 1 experience
suggest roughly real-time-ish transcription on 2 cores; the VAD gating and
bounded queues keep the overlay responsive regardless.

## 7. Verification summary

- **213 backend test cases**: the previous 210-test suite plus three
  regression cases ensuring cache results are isolated by engine/configuration
  in both the subtitle service and REST API, including SQLite persistence.
- **111 extension tests** (was 79): +9 capturer, +12 relay, +11 cue box.
- **Browser-simulation harness** (4 scenarios, no browser needed): 9
  content scripts boot cleanly in a browser-like sandbox (the original
  `root is not defined` regression class), a delivered `pf-audio-cue`
  renders the Persian text into the player DOM, and the service worker
  toggles audio mode and relays cues.
- **Live end-to-end** (`scripts/pf-e2e-audio.js`): real HTTP + WebSocket
  against `uvicorn`: `/api/health`, `/api/asr`, file transcription with
  translations (segments at [0, 2.01] s and [3, 6] s exactly matching the
  synthesized pattern), and the full streaming session with 48 kHz stereo
  input normalization.
