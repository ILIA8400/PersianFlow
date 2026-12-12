# PersianFlow

**Local, privacy-first English → Persian translation for YouTube subtitles.**

PersianFlow translates English YouTube subtitles into natural Persian entirely on your own machine. Subtitles and audio never leave your computer — no cloud translation APIs, no telemetry. It is built for CPU-only, modest hardware: Windows 11, ~12 GB RAM, Intel Core i3 12th/13th generation, no dedicated GPU.

## Current status

**Phase 1 of 6 (local translation engine) is complete, tested, and benchmarked.**

| Phase | Scope | Status |
|---|---|---|
| 1 | Local translation engine, CLI, benchmarks | Done |
| 2 | SRT/VTT subtitle translation + SQLite cache | Planned |
| 3 | FastAPI backend (REST + WebSocket) | Planned |
| 4 | Chrome extension (Manifest V3) overlay | Planned |
| 5 | Audio mode (faster-whisper transcription) | Planned |
| 6 | Optimization | Planned |

Details: [docs/development-roadmap.md](docs/development-roadmap.md)

## What works today

- Two interchangeable local translation engines behind one interface:
  - **Ollama + TranslateGemma 4B** — primary quality candidate (needs ~8 GB RAM)
  - **NLLB-200-distilled-600M via CTranslate2 INT8** — measured in this repo: ~1.4 GB RAM, 212–811 ms/segment on a 2-core VM, much faster with batching
- A **mock engine** for offline demos and tests (no model download needed)
- Versioned, configurable translation prompts:
  - `v1` — the official TranslateGemma prompt (per Google's prompt guide)
  - `v2` — subtitle-tuned variant with optional context support
  - custom prompt files with placeholder validation
- CLI: translate one line, whole subtitle files (line-per-segment, blank lines preserved), or interactively; latency stats; distinct exit codes
- Benchmark tool measuring model load time, RAM before/after, per-segment latency (avg/p50/p95), and throughput per batch size
- 115 unit and integration tests — all AI backends mocked, tests run without any model

## Architecture

```
┌─────────────────────────── Phase 1 (done) ───────────────────────────┐
│                                                                       │
│  CLI (app/cli.py) ──► config ──► engine factory ──► engine instance   │
│                                                  │                    │
│                          ┌───────────────────────┼──────────────┐     │
│                          ▼                       ▼              ▼     │
│                 OllamaTranslationEngine   CTranslate2NllbEngine Mock  │
│                 (TranslateGemma 4B)      (NLLB-600M INT8)     (test) │
│                          │                       │                    │
│                          ▼                       ▼                    │
│                 versioned prompts           FLORES-200 codes          │
│                 (core/prompts.py)          (eng↔eng_Latn, fa↔pes_Arab)│
└───────────────────────────────────────────────────────────────────────┘

┌────────────────────────── Later phases ──────────────────────────────┐
│ FastAPI backend (3) ──► subtitle service (2: SRT/VTT + SQLite cache)  │
│        │                                                              │
│        ▼                                                              │
│ Chrome extension (4: capture captions, RTL overlay)                   │
│        │                                                              │
│        ▼                                                              │
│ Audio mode (5: tabCapture ─► faster-whisper ─► translate ─► overlay)  │
└───────────────────────────────────────────────────────────────────────┘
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
- FFmpeg — only needed later, in Phase 5 (audio mode)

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

~3.3 GB download; Ollama recommends ~8 GB RAM for the 4B model. Ollama must be running (`ollama serve` starts automatically with the app).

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

:: interactive mode
python -m app.cli --engine ollama --interactive

:: offline demo, no model needed
python -m app.cli --engine mock "Hello world"

:: subtitle-tuned prompt with previous-line context
python -m app.cli --engine ollama --prompt-version v2 --context "Open the terminal" "Let me zoom in a bit"
```

**Exit codes:** `0` OK · `10` engine/model unavailable · `11` translation failed · `12` invalid input or configuration.

**Batching note:** measured on 2 CPU cores, NLLB translates a segment in ~811 ms when sent one-by-one but ~212 ms at batch size 8. The extension (Phase 4) will send segments in small contextual batches, never word-by-word.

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
```

115 tests covering: language-code normalization, prompt building and validation, config layering, all three engines (HTTP/CTranslate2 fully mocked), CLI behavior and exit codes, and a benchmark end-to-end run. No model downloads required.

## Privacy and security

- Translation runs entirely on your machine; no subtitle text is ever sent anywhere except to your own localhost processes (Ollama or the in-process NLLB engine).
- The Phase 3 backend will bind to localhost only.
- Model weights, environment files, and `backend/config.json` are git-ignored by default.
- The NLLB-200 weights are licensed CC-BY-NC 4.0 (non-commercial). TranslateGemma is under the Gemma Terms of Use. Review both if your use is commercial.

## Project structure

```
PersianFlow/
├── backend/
│   ├── app/
│   │   ├── cli.py                 # Phase 1 CLI
│   │   ├── core/                  # config, prompts, factory, errors
│   │   ├── engines/               # base, ollama, ct2-nllb, mock
│   │   └── utils/                 # language codes
│   ├── scripts/                   # benchmark, model download/conversion
│   ├── tests/                     # 115 tests (mocked engines)
│   ├── results/                   # benchmark reports (JSON)
│   ├── config.example.json
│   └── requirements.txt
├── docs/
├── extension/                     # Phase 4 (placeholder)
├── models/                        # downloaded models (git-ignored)
├── .gitignore
└── README.md
```

## Roadmap

- **Phase 2** — SRT/VTT parsing, timestamp-preserving translation, SQLite translation cache
- **Phase 3** — FastAPI backend: `/api/health`, `/api/models`, `/api/translate`, `/api/translate/subtitles`, `/api/transcribe`, `WS /ws/subtitles`
- **Phase 4** — Chrome extension (Manifest V3): caption capture, RTL overlay, settings
- **Phase 5** — Audio mode: tab capture → faster-whisper (INT8 CPU) → translate → overlay
- **Phase 6** — Memory/latency optimization, error handling, documentation polish

## Troubleshooting

| Symptom | Fix |
|---|---|
| `engine unavailable: cannot reach Ollama` | Start the Ollama app, or `ollama serve`. Default URL `http://localhost:11434`. |
| `model 'translategemma:4b' is not present` | `ollama pull translategemma:4b` |
| `NLLB model directory not found` | Run `python scripts\download_nllb_ct2.py`, or set `nllb.model_path` in `backend/config.json`. |
| `ctranslate2/transformers are not installed` | `pip install -r requirements.txt` |
| Translations feel slow | Use batch mode (`--file`, batch size from config) and the NLLB engine on low-RAM machines; see the benchmark doc. |
| Ollama feels RAM-hungry on 12 GB | Prefer NLLB INT8 (~1.4 GB), or close Ollama when unused (`ollama stop translategemma:4b`). |
| `unsupported language 'xx'` | Only `en` (English) and `fa` (Persian) are wired up in Phase 1; aliases like `fa-IR`, `fas`, `Persian` are accepted. |

## Documentation

- [docs/architecture.md](docs/architecture.md) — components, interfaces, data flow
- [docs/development-roadmap.md](docs/development-roadmap.md) — phase plan and acceptance criteria
- [docs/model-benchmarks.md](docs/model-benchmarks.md) — measured model performance
