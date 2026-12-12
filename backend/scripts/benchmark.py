#!/usr/bin/env python3
"""Benchmark a translation engine on a realistic English subtitle corpus.

Records (spec section 9):
  * engine and model name
  * model load time
  * process RSS and system RAM before/after loading
  * per-segment latency (average, p50, p95) per batch size
  * throughput (segments/second)
  * sample translations for manual quality review

Results are saved as JSON under ``backend/results/`` and summarized on stdout.
No automatic quality score is computed: sample translations are printed for
human review (see docs/model-benchmarks.md).

Usage (from the backend directory):

    python scripts/benchmark.py --engine nllb --model ../models/nllb-200-distilled-600M-ct2-int8
    python scripts/benchmark.py --engine ollama --model translategemma:4b
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import psutil  # noqa: E402

from app.core.config import load_config  # noqa: E402
from app.core.errors import EngineNotAvailableError, TranslationFailedError  # noqa: E402
from app.core.factory import SUPPORTED_ENGINES, create_engine  # noqa: E402

DEFAULT_CORPUS = BACKEND_DIR / "tests" / "data" / "benchmark_subtitles.txt"
DEFAULT_RESULTS_DIR = BACKEND_DIR / "results"
MiB = 1024 * 1024


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Benchmark a translation engine on realistic subtitles",
    )
    parser.add_argument("--engine", choices=SUPPORTED_ENGINES, required=True)
    parser.add_argument("--model", default=None,
                        help="model id (Ollama) or model directory (NLLB)")
    parser.add_argument("--config", default=None)
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    parser.add_argument("--batch-sizes", default="1,4,8",
                        help="comma-separated batch sizes (default: 1,4,8)")
    parser.add_argument("--repeats", type=int, default=2,
                        help="passes over the corpus per batch size (default: 2)")
    parser.add_argument("--warmup", type=int, default=1,
                        help="warmup segments translated before timing (default: 1)")
    parser.add_argument("--samples", type=int, default=8,
                        help="sample translations kept for quality review (default: 8)")
    parser.add_argument("--max-segments", type=int, default=None,
                        help="use only the first N segments of the corpus")
    parser.add_argument("--output-dir", default=str(DEFAULT_RESULTS_DIR))
    parser.add_argument("--ollama-url", default=None)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--prompt-version", default=None)
    return parser.parse_args(argv)


def read_corpus(path, max_segments=None):
    lines = [ln.strip() for ln in Path(path).read_text(encoding="utf-8").splitlines()]
    lines = [ln for ln in lines if ln]
    if max_segments:
        lines = lines[:max_segments]
    return lines


def _percentile(sorted_values, fraction):
    if not sorted_values:
        return 0.0
    index = int(round(fraction * (len(sorted_values) - 1)))
    index = max(0, min(len(sorted_values) - 1, index))
    return sorted_values[index]


def _system_info():
    return {
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "python": platform.python_version(),
        "cpu_count_logical": psutil.cpu_count(logical=True) or os.cpu_count(),
        "ram_total_mb": round(psutil.virtual_memory().total / MiB, 1),
    }


def run_batch_passes(engine, corpus, source, target, batch_sizes, repeats):
    results = []
    for batch_size in batch_sizes:
        per_segment_ms = []
        total_seconds = 0.0
        segments_done = 0
        for _ in range(repeats):
            for start in range(0, len(corpus), batch_size):
                chunk = corpus[start:start + batch_size]
                t0 = time.perf_counter()
                engine.translate_batch(chunk, source, target)
                elapsed = time.perf_counter() - t0
                per_segment_ms.append(elapsed * 1000.0 / len(chunk))
                total_seconds += elapsed
                segments_done += len(chunk)
        values = sorted(per_segment_ms)
        results.append({
            "batch_size": batch_size,
            "segments": segments_done,
            "avg_latency_ms": round(statistics.mean(values), 1),
            "p50_latency_ms": round(_percentile(values, 0.50), 1),
            "p95_latency_ms": round(_percentile(values, 0.95), 1),
            "segments_per_second": round(segments_done / total_seconds, 2),
        })
    return results


def main(argv=None):
    args = parse_args(argv)
    config = load_config(args.config)
    source, target = config.source_language, config.target_language

    corpus = read_corpus(args.corpus, args.max_segments)
    if not corpus:
        print(f"corpus is empty or missing: {args.corpus}", file=sys.stderr)
        return 2

    try:
        engine = create_engine(args.engine, config, model=args.model,
                               prompt_version=args.prompt_version,
                               ollama_url=args.ollama_url, threads=args.threads)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    process = psutil.Process()
    rss_before_mb = process.memory_info().rss / MiB
    available_before_mb = psutil.virtual_memory().available / MiB

    try:
        t0 = time.perf_counter()
        engine.load()
        load_seconds = time.perf_counter() - t0
    except EngineNotAvailableError as exc:
        print(f"engine unavailable: {exc}", file=sys.stderr)
        return 10

    rss_after_mb = process.memory_info().rss / MiB
    available_after_mb = psutil.virtual_memory().available / MiB

    if args.warmup > 0 and corpus:
        try:
            engine.translate_batch(corpus[: min(args.warmup, len(corpus))],
                                   source, target)
        except TranslationFailedError as exc:
            print(f"warmup translation failed: {exc}", file=sys.stderr)
            return 11

    batch_sizes = sorted({int(x) for x in args.batch_sizes.split(",") if x.strip()})
    try:
        batch_results = run_batch_passes(engine, corpus, source, target,
                                         batch_sizes, args.repeats)
    except (EngineNotAvailableError, TranslationFailedError) as exc:
        print(f"benchmark failed: {exc}", file=sys.stderr)
        return 11

    samples = []
    try:
        for line in corpus[: args.samples]:
            samples.append({"en": line, "fa": engine.translate(line, source, target)})
    except (EngineNotAvailableError, TranslationFailedError) as exc:
        print(f"sample translation failed: {exc}", file=sys.stderr)
        return 11

    engine_info = engine.info()
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "engine": args.engine,
        "engine_info": engine_info,
        "system": _system_info(),
        "memory_note": (
            "rss_before/after captures the benchmark process (in-process engines "
            "like NLLB); for out-of-process engines like Ollama compare "
            "system_available_before/after instead"
        ),
        "corpus": {"path": str(args.corpus), "segments": len(corpus),
                   "repeats": args.repeats},
        "model_load": {
            "seconds": round(load_seconds, 3),
            "rss_before_mb": round(rss_before_mb, 1),
            "rss_after_mb": round(rss_after_mb, 1),
            "rss_delta_mb": round(rss_after_mb - rss_before_mb, 1),
            "system_available_before_mb": round(available_before_mb, 1),
            "system_available_after_mb": round(available_after_mb, 1),
        },
        "batches": batch_results,
        "samples": samples,
    }

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = output_dir / f"benchmark_{args.engine}_{stamp}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    system = report["system"]
    load = report["model_load"]
    print("=== YoutubePersianTranslator benchmark ===")
    print(f"Engine : {args.engine} | model: {engine_info.get('model')}")
    print(f"System : {system['processor']} ({system['machine']}), "
          f"{system['cpu_count_logical']} logical CPUs, "
          f"{system['ram_total_mb']:.0f} MB RAM")
    print(f"Corpus : {len(corpus)} segments x {args.repeats} repeats "
          f"({args.corpus})")
    print(f"Load   : {load['seconds']} s | process RSS "
          f"{load['rss_before_mb']} -> {load['rss_after_mb']} MB "
          f"(+{load['rss_delta_mb']} MB)")
    print(f"RAM available: {load['system_available_before_mb']} -> "
          f"{load['system_available_after_mb']} MB")
    print()
    print(f"{'batch':>5} | {'segments':>8} | {'avg ms/seg':>10} | "
          f"{'p50 ms':>8} | {'p95 ms':>8} | {'seg/s':>7}")
    for row in batch_results:
        print(f"{row['batch_size']:>5} | {row['segments']:>8} | "
              f"{row['avg_latency_ms']:>10} | {row['p50_latency_ms']:>8} | "
              f"{row['p95_latency_ms']:>8} | {row['segments_per_second']:>7}")
    print()
    print("Sample translations (for human quality review):")
    for sample in samples:
        print(f"  EN: {sample['en']}")
        print(f"  FA: {sample['fa']}")
    print()
    print(f"Report saved to: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
