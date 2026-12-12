# Model Benchmarks — Phase 1

Measured on 2026-12-12 with `backend/scripts/benchmark.py` on a realistic
YouTube-style corpus (35 conversational English subtitle segments about a
programming tutorial, `backend/tests/data/benchmark_subtitles.txt`).

## Honest hardware disclosure

The numbers below were measured in the development sandbox, **not** on the
target machine. The sandbox is weaker than the specified target hardware:

| | Benchmark machine (sandbox) | Target machine (spec) |
|---|---|---|
| CPU | Intel Xeon VM, **2 cores / 2 threads** | Core i3 12th/13th gen (4+ cores, 8 threads) |
| RAM | 4.1 GB | ~12 GB |
| OS | Linux (VM) | Windows 11 |

Consequences: absolute latency on the target i3 should be **better** than
reported here (more cores help CTranslate2 batching directly). The
TranslateGemma 4B engine could not be measured at all in the sandbox
(it requires ~8 GB RAM; the sandbox has 4.1 GB) — its benchmark must be run
on the target machine, command below.

## NLLB-200-distilled-600M, CTranslate2 INT8 (measured)

Model: `mydubber-org/nllb-200-distilled-600M-ct2-int8` (pre-converted INT8,
~601 MB on disk). Settings: `device=cpu`, `compute_type=int8`,
`inter_threads=1`, `intra_threads=auto (2)`, `beam_size=2`. Corpus: 35
segments × 2 repeats per batch size, after 1 warmup segment.

### Memory and load

| Metric | Value |
|---|---|
| Model load time | **4.1 s** (cold, from disk) |
| Process RSS before load | 34.6 MB |
| Process RSS after load + translate | 1,429.8 MB (**+1.4 GB**) |
| System available RAM drop | ~1.4 GB |

Interpretation: the engine fits comfortably in the 12 GB target even with a
browser running; it even fit in the 4.1 GB sandbox with ~2.2 GB to spare.

### Latency and throughput (per segment)

| Batch size | avg ms/segment | p50 | p95 | segments/second |
|---|---|---|---|---|
| 1 | 811.2 | 784.9 | 1136.2 | 1.23 |
| 4 | 314.5 | 311.1 | 369.1 | 3.19 |
| 8 | **212.0** | 179.3 | 350.1 | **5.16** |

Key finding: **batching is the dominant optimization** — 3.8× throughput at
batch 8 vs batch 1 on just 2 cores. The Phase 4 extension should send
caption segments in small contextual batches (never word-by-word), and the
Phase 3 API should accept batch requests.

### Quality observations (human review)

Good, natural conversational Persian; concise, subtitle-appropriate length.
Examples:

- "Hey everyone, welcome back to the channel." → «سلام همه، به کانال خوش آمدید»
- "Before we start, make sure you have Python installed on your machine."
  → «قبل از اینکه شروع کنیم، مطمئن شوید که پایتون روی ماشینتان نصب شده است.»
- "Let's open the terminal and create a new project folder."
  → «بیایید ترمینال رو باز کنیم و یک پوشه پروژه جدید بسازیم.»

Weaknesses observed (expected for a 2022-era 600M MT model):

- Technical names can be mangled: "I'll name it my-app" was translated as if
  "my app" («اپلیکیشن من») — the model has no instruction-following, so
  names/keywords are not preserved reliably.
- Occasional wrong word senses: "error" → «اشتباه» (mistake) instead of
  «خطا».
- Register inconsistency: formal and colloquial Persian can mix across
  segments.

## TranslateGemma 4B via Ollama (requirements + how to benchmark)

Could **not** be measured in the sandbox (needs ~8 GB RAM). Documented facts
(from the Ollama model library and Google's model card):

| | Value |
|---|---|
| Download size (`translategemma:4b`, Q4) | ~3.3 GB |
| Recommended RAM | ~8 GB |
| Context window | 128K |
| Source | <https://ollama.com/library/translategemma> |
| License | Gemma Terms of Use |

Expected strengths vs NLLB: instruction-following (preserve names and
programming keywords, concise subtitle style, no commentary — enforced by
the official prompt template `v1` implemented in this repo) and contextual
translation (prompt `v2` supports previously translated lines). Expected
cost: higher latency per segment and ~6× the RAM of NLLB.

**Run this on the target Windows machine to get real numbers:**

```bat
ollama pull translategemma:4b
cd backend
python scripts\benchmark.py --engine ollama --model translategemma:4b
```

The report JSON (avg/p50/p95 per batch size, load time, RAM) is written to
`backend\results\` for comparison with the NLLB numbers above. On a 12 GB
machine, close the browser before running to get stable RAM figures.

## Recommendation (Phase 1)

- **NLLB-600M INT8 is the safe default** for the 12 GB / i3 target: ~1.4 GB
  RAM, real-time-capable throughput with batching (~5 segments/s even on a
  2-core VM), adequate subtitle quality.
- **TranslateGemma 4B is the quality candidate** for users who can spare
  ~8 GB RAM; benchmark it on the target machine before committing — the
  spec explicitly forbids assuming performance from download size.
- The engine abstraction means both choices (and future models) can be
  swapped per deployment without touching business logic.

## Licenses

- NLLB-200 weights: **CC-BY-NC 4.0** (non-commercial). Fine for personal
  use; review the license if your product is commercial.
- TranslateGemma: Gemma Terms of Use.

## Reproduce

```bat
cd backend
python scripts\download_nllb_ct2.py
python scripts\benchmark.py --engine nllb --batch-sizes 1,4,8 --repeats 2
```

Raw report for the run described here:
`backend/results/benchmark_nllb_20261212-114005.json`
