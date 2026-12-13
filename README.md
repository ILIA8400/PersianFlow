# PersianFlow

**Local, privacy-first English → Persian translation for YouTube subtitles.**

PersianFlow translates English YouTube subtitles into natural Persian entirely on your own machine. Subtitles and audio never leave your computer — no cloud translation APIs, no telemetry. It is built for CPU-only, modest hardware: Windows 11, ~12 GB RAM, Intel Core i3 12th/13th generation, no dedicated GPU.

## Current status

**All six phases are implemented: local translation, subtitle processing,
the FastAPI backend, Chrome extension, audio transcription, and persistent
caching. The repository includes 213 backend and 111 extension automated
tests; run them using the commands in [Testing](#testing).**

| Phase | Scope | Status |
|---|---|---|
| 1 | Local translation engine, CLI, benchmarks | Done |
| 2 | SRT/VTT subtitle translation (timestamp-preserving) + LRU cache | Done |
| 3 | FastAPI backend (REST + WebSocket, localhost-only) | Done |
| 4 | Chrome extension (Manifest V3) overlay | Done |
| 5 | Audio mode (faster-whisper transcription) | Done |
| 6 | Optimization (incl. SQLite cache persistence) | Done |

Details: [docs/development-roadmap.md](docs/development-roadmap.md) · [docs/phases-2-3.md](docs/phases-2-3.md) · [docs/phase-4.md](docs/phase-4.md) · [docs/phase-5-6.md](docs/phase-5-6.md)

## What works today

- Two interchangeable local translation engines behind one interface:
  - **Ollama + TranslateGemma 4B** — primary quality candidate (needs ~8 GB RAM)
  - **NLLB-200-distilled-600M via CTranslate2 INT8** — measured in this repo: ~1.4 GB RAM, 212–811 ms/segment on a 2-core VM, much faster with batching
- A **mock engine** for offline demos and tests (no model download needed)
- Versioned, configurable translation prompts:
  - `v1` — the official TranslateGemma prompt (per Google's prompt guide)
  - `v2` — subtitle-tuned variant with optional context support
  - custom prompt files with placeholder validation
- CLI: translate one line, whole subtitle files (line-per-segment, blank lines preserved), **SRT/VTT subtitle files with exact timestamp preservation**, or interactively; latency stats; distinct exit codes
- **Subtitle pipeline**: SRT/VTT parsing, context-aware cue grouping, boundary repair that splits each translated group back across its cues, and an LRU cache so duplicate lines translate once
- **Local API server** (FastAPI, defaults to `127.0.0.1`): REST endpoints for text and subtitle translation, a bounded session store for the extension, and a WebSocket that streams translation progress group by group
- **Chrome extension (Manifest V3)**: overlays Persian subtitles directly on YouTube —
  - caption acquisition through the timedtext API (live-DOM observer as fallback),
  - progressive WebSocket translation with live progress in the popup,
  - session replay: re-watching a video costs zero re-translation,
  - an RTL overlay with bilingual mode, colors, size, opacity and position
    settings that apply live, working through pause/seek/speed, fullscreen
    and player resizes
- **Audio mode (Phase 5)**: for videos with no captions — the extension captures
  tab audio (offscreen document + tabCapture), streams 16 kHz PCM to
  `/ws/transcribe`, and shows live Persian cues from local faster-whisper
  transcription; bounded queues with backpressure warnings keep memory flat
- **Persistent translation cache (Phase 6, opt-in)**: SQLite-backed LRU that
  survives backend restarts (`"cache": {"enabled": true}` in config.json)
- Benchmark tool measuring model load time, RAM before/after, per-segment latency (avg/p50/p95), and throughput per batch size
- 210 backend + 111 extension unit tests — all AI backends mocked, tests run without any model

## Architecture

```
┌─────────────────────── Phases 1-3 (done) ─────────────────────────────┐
│                                                                        │
│  CLI (app/cli.py) ──► config ──► engine factory ──► engine instance    │
│                                       │                                │
│             ┌─────────────────────────┼──────────────────┐           │
│             ▼                         ▼                  ▼           │
│    OllamaTranslationEngine   CTranslate2NllbEngine    Mock            │
│    (TranslateGemma 4B)      (NLLB-600M INT8)     (offline test)       │
│             │                         │                                │
│             ▼                         ▼                                │
│    versioned prompts          FLORES-200 codes                         │
│    (core/prompts.py)       (eng↔eng_Latn, fa↔pes_Arab)                │
│                                                                        │
│  Subtitle pipeline (app/subtitles):                                    │
│    SRT/VTT ─► parse ─► context groups ─► engine + LRU cache            │
│             ─► boundary repair ─► write (timestamps untouched)        │
│                                                                        │
│  Local server (app/server): FastAPI on 127.0.0.1                       │
│    REST /api/* + WS /ws/subtitles + bounded session store              │
└────────────────────────────────────────────────────────────────────────┘

┌────────────────────── Phase 4 (done) ──────────────────┐
│ Chrome extension (extension/, MV3, no build step)                    │
│   timedtext captions ─► VTT ─► WS /ws/subtitles ─► RTL overlay       │
│   synced to video.currentTime; sessions replayed without re-work     │
│   popup: status + engine + appearance settings                        │
└────────────────────────────────────────────────────────────────────┘

┌────────────────────── Phase 5 (done) ──────────────────┐
│ Audio mode: tab capture (offscreen doc) ─► WS /ws/transcribe ─►       │
│ faster-whisper INT8 ─► translate ─► live RTL cue box (no captions   │
│ needed; bounded queues + backpressure keep memory flat)              │
└────────────────────────────────────────────────────────────────────┘

┌────────────────────── Phase 6 (done) ──────────────────┐
│ Optimization: SQLite persistent cache (opt-in), cache + pipeline     │
│ benchmarks, upload caps, documentation polish                         │
└────────────────────────────────────────────────────────────────────┘
```

Full component description: [docs/architecture.md](docs/architecture.md)

## Requirements

**Target hardware** (the design constraint — verified against it):

- Windows 11, ~12 GB RAM, Intel Core i3 12th/13th gen, no dedicated GPU
- CPU INT8 inference everywhere; models chosen so that RAM never exhausts

**Software**

- Python 3.11 or 3.12
- For the Ollama engine: [Ollama for Windows](https://ollama.com/download)
- For the NLLB engine: ~1 GB disk for the INT8 model (downloaded by script)
- No separate FFmpeg installation is required by the current WAV/extension audio pipeline.

## Installation (Windows)

### 1. Python environment

```bat
git clone https://github.com/ILIA8400/PersianFlow.git
cd PersianFlow\backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

(For development/tests: `pip install -r requirements-dev.txt`)

### 2. Option A — NLLB engine (small, CPU-friendly)

```bat
python scripts\download_nllb_ct2.py
```

Downloads ~620 MB of INT8 weights into `models\nllb-200-distilled-600M-ct2-int8`. Runtime RAM is ~1.4 GB.

### 2. Option B — Ollama engine (primary quality candidate)

1. Install Ollama: <https://ollama.com/download>
2. Pull the model:

```bat
ollama pull translategemma:4b
```

~3.3 GB download; Ollama recommends ~8 GB RAM for the 4B model. Start the Ollama desktop app, or run `ollama serve` in a terminal before using this engine.

Both engines can be installed side by side and switched with one flag.

### 3. Configuration (optional)

Defaults work out of the box. To customize, copy `backend/config.example.json` to `backend/config.json` (it is git-ignored) and edit:

| Setting | Default | Meaning |
|---|---|---|
| `default_engine` | `ollama` | `ollama`, `nllb`, or `mock` |
| `ollama.model` | `translategemma:4b` | any Ollama model id |
| `ollama.url` | `http://localhost:11434` | Ollama server address |
| `nllb.model_path` | `models/nllb-200-distilled-600M-ct2-int8` | CT2 model directory (relative paths resolve from the project root) |
| `nllb.compute_type` | `int8` | CPU quantization |
| `nllb.beam_size` | `2` | beam search width |
| `prompt_version` | `v1` | `v1` official TranslateGemma prompt, `v2` subtitle-tuned |
| `limits.max_input_chars` | `5000` | rejects absurdly long segments |
| `limits.batch_size` | `16` | segments per batch in file mode |
| `server.port` | `8000` | local API server port |
| `server.max_body_bytes` | `2097152` | subtitle upload cap (2 MB) |
| `server.max_sessions` | `50` | stored translated cue sets |
| `server.session_ttl_seconds` | `21600` | session expiry (6 h) |
| `server.auto_unload` | `false` | free the NLLB model's RAM after large batches |

## Usage

All commands run from the `backend` directory with the venv active.

```bat
:: single sentence (uses the default engine from config)
python -m app.cli "I have been working on this project."

:: explicit engine / model
python -m app.cli --engine ollama "Hello world"
python -m app.cli --engine nllb "Hello world"

:: translate a subtitle file (one segment per line) with latency stats
python -m app.cli --engine nllb --file tests\data\benchmark_subtitles.txt --show-stats

:: translate an SRT subtitle file (Phase 2 mode: timestamps preserved, contextual grouping)
python -m app.cli --engine nllb --subtitles video.srt --show-stats

:: same, with 4 parallel translation workers for the cue groups
python -m app.cli --engine ollama --subtitles video.vtt --workers 4

:: interactive mode
python -m app.cli --engine ollama --interactive

:: offline demo, no model needed
python -m app.cli --engine mock "Hello world"

:: Phase 5: transcribe a WAV file to a translated VTT (offline with the mock ASR)
python -m app.cli --engine mock --asr mock --transcribe sample.wav

:: subtitle-tuned prompt with previous-line context
python -m app.cli --engine ollama --prompt-version v2 --context "Open the terminal" "Let me zoom in a bit"
```

**Exit codes:** `0` OK · `10` engine/model unavailable · `11` translation failed · `12` invalid input or configuration.

**Batching note:** measured on 2 CPU cores, NLLB translates a segment in ~811 ms when sent one-by-one but ~212 ms at batch size 8. The Phase 4 extension sends whole cue lists once, so the backend can batch context-aware groups — never word-by-word.

### Run the local API server (Phase 3)

```bat
python scripts\run_server.py
python scripts\run_server.py --port 8000 --engine nllb
```

The server **defaults** to `127.0.0.1`. Keep this default for local-only use; `run_server.py` exposes a `--host` option, so do not override it with a network-facing address. Interactive docs (Swagger UI) are served at `http://127.0.0.1:8000/api/docs`.

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/health` (alias `/health`) | GET | liveness + default engine |
| `/api/models` | GET | engines with load state |
| `/api/translate` | POST | one text → translation (with cache + latency info) |
| `/api/translate/subtitles` | POST | SRT/VTT (JSON or file upload) → translated file |
| `/api/subtitles/sessions` | POST/GET | store/fetch translated cue sets by id |
| `/ws/subtitles` | WebSocket | progressive translation + session replay |
| `/api/asr` | GET | ASR engines with load state |
| `/api/transcribe` | POST | WAV file → timestamped transcript (+ translation) |
| `/ws/transcribe` | WebSocket | live PCM audio → streamed Persian cues |

Example:

```bat
curl -X POST http://127.0.0.1:8000/api/translate -H "content-type: application/json" -d "{\"text\":\"Hello world\"}"
```

### Install the Chrome extension (Phase 4)

1. Generate the toolbar icons once (Python standard library only, no pip):

   ```bat
   python extension\tools\make_icons.py
   ```

   (Until then Chrome shows its default puzzle icon — the extension works regardless.)

2. Start the local backend as above (`python scripts\run_server.py` from `backend\`).

3. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the `extension\` folder.

4. Open a YouTube video with English captions. The Persian overlay appears once translation completes; the popup (toolbar icon) shows backend/engine/page status, lets you switch engines, re-translate the current video, and tune the overlay (bilingual mode, font, size, colors, opacity, anchor, distance).

5. Videos are cached as backend sessions — revisiting replays instantly without re-translating (up to the 6 h session TTL).

Details, permissions and troubleshooting: [extension/README.md](extension/README.md) · report: [docs/phase-4.md](docs/phase-4.md).

### Benchmark a model yourself

```bat
python scripts\benchmark.py --engine nllb
python scripts\benchmark.py --engine ollama --model translategemma:4b
```

Records model load time, RAM before/after, avg/p50/p95 latency per batch size, throughput, and sample translations for quality review. Results are saved as JSON under `backend\results\`.

Phase 1 measured results: [docs/model-benchmarks.md](docs/model-benchmarks.md)

## Testing

```bat
pip install -r requirements-dev.txt
python -m pytest tests -q
node --test extension\tests\*.test.js
```

213 backend tests covering (including engine-specific cache regression cases): language-code normalization, prompt building and validation, config layering, all three engines (HTTP/CTranslate2 fully mocked), CLI behavior and exit codes (including `--subtitles` mode), a benchmark end-to-end run, the full subtitle pipeline (parsers, grouping, boundary repair, cache, parallel workers), and the API server contract (REST error paths, WebSocket progress, session replay). No model downloads required.

111 extension tests (Node 18+, zero npm dependencies) covering: WebVTT serialization, cue selection and sync semantics (pause/seek/speed/overlap), duplicate suppression, session cache eviction, settings validation, timedtext parsing and English-track picking, `ytInitialPlayerResponse` extraction, the WebSocket/REST client protocol against fakes, the tab-audio capturer (PCM conversion, socket protocol, lifecycle), the audio relay (offscreen orchestration, per-tab state) and the live audio cue box (timers, bilingual mode, bounds).

## Privacy and security

- Translation runs entirely on your machine; no subtitle text is ever sent anywhere except to your own localhost processes (Ollama or the in-process NLLB engine).
- The backend binds to `127.0.0.1` by default; CORS allows Chrome-extension origins and local development origins. Do not expose the server on a public interface.
- The extension declares `storage`, `tabCapture`, and `offscreen` permissions, plus YouTube and localhost host permissions. It contacts YouTube to load the watch page/caption track, and sends captured subtitle/audio content only to the local backend for processing; it does not send that content to a cloud translation or transcription provider.
- Subtitle uploads are capped at 2 MB; sessions and the translation cache are bounded, so memory stays predictable.
- Model weights, generated model artifacts, environment files, and `backend/config.json` are git-ignored by default.
- The NLLB-200 weights are licensed CC-BY-NC 4.0 (non-commercial). TranslateGemma is under the Gemma Terms of Use. Review both if your use is commercial.

## Project structure

```
PersianFlow/
├── backend/
│   ├── app/
│   │   ├── cli.py                 # CLI (text / file / subtitles / interactive)
│   │   ├── core/                  # config, prompts, factory, errors
│   │   ├── engines/               # base, ollama, ct2-nllb, mock
│   │   ├── subtitles/             # models, parsers, grouping, splitter,
│   │   │                          # cache, service (Phase 2)
│   │   ├── server/                # FastAPI app, registry, routes, sessions
│   │   │                          # (defaults to localhost)
│   │   └── utils/                 # language codes
│   ├── scripts/                   # benchmark, model download/conversion,
│   │                              # run_server
│   ├── tests/                     # 213 backend tests
│   ├── results/                   # benchmark reports (JSON)
│   ├── config.example.json
│   ├── requirements.txt
│   └── requirements-dev.txt
├── docs/
├── extension/                     # Phase 4: Chrome extension (MV3)
│   ├── content/                   # vtt, settings, caption-capture, video-sync,
│   │                              # cue-store, overlay, backend-client, main
│   ├── background/                # service worker (badge + status relay)
│   ├── popup/                     # status + controls + appearance
│   ├── tests/                     # 111 Node unit tests (no dependencies)
│   ├── tools/make_icons.py        # stdlib-only icon generator
│   └── icons/                     # generated PNGs (git-ignored)
├── models/                        # downloaded models (git-ignored)
├── .gitignore
└── README.md
```

## Roadmap

All six phases are complete. Ideas beyond v1: quality evaluation suites,
streaming batching improvements, other source languages.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `engine unavailable: cannot reach Ollama` | Start the Ollama app, or `ollama serve`. Default URL `http://localhost:11434`. |
| `model 'translategemma:4b' is not present` | `ollama pull translategemma:4b` |
| `NLLB model directory not found` | Run `python scripts\download_nllb_ct2.py`, or set `nllb.model_path` in `backend/config.json`. |
| `ctranslate2/transformers are not installed` | `pip install -r requirements.txt` |
| Translations feel slow | Use batch mode (`--file`, batch size from config) and the NLLB engine on low-RAM machines; see the benchmark doc. |
| Ollama feels RAM-hungry on 12 GB | Prefer NLLB INT8 (~1.4 GB), or close Ollama when unused (`ollama stop translategemma:4b`), or enable `server.auto_unload` for the NLLB engine. |
| `cannot parse subtitle file` | Check the file is SRT or VTT (`WEBVTT` header) with `-->` timing lines; or pass `--subtitle-format srt/vtt` explicitly. |
| Server returns 413 | Subtitle upload exceeds the 2 MB cap — split the file or raise `server.max_body_bytes`. |
| `unsupported language 'xx'` | Only `en` (English) and `fa` (Persian) are wired up in Phase 1; aliases like `fa-IR`, `fas`, `Persian` are accepted. |
| Popup: `Backend — Offline` | The extension needs the local server: `python scripts\run_server.py` from `backend\`. |
| Overlay missing on a live stream | Live videos have no timedtext track; the extension falls back to live capture — enable YouTube CC. |
| Persian overlay overlaps YouTube's own captions | Turn YouTube CC off (the extension works without it), or raise the overlay distance in the popup. |

## Documentation

- [docs/architecture.md](docs/architecture.md) — components, interfaces, data flow
- [docs/development-roadmap.md](docs/development-roadmap.md) — phase plan and acceptance criteria
- [docs/model-benchmarks.md](docs/model-benchmarks.md) — measured model performance
- [docs/phases-2-3.md](docs/phases-2-3.md) — subtitle pipeline + local server report
- [docs/phase-4.md](docs/phase-4.md) — Chrome extension report
- [extension/README.md](extension/README.md) — extension install, permissions, troubleshooting
