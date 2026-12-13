"""Command line interface: local English -> Persian translation.

Run from the ``backend`` directory::

    python -m app.cli --engine mock "Hello world"                       # offline demo
    python -m app.cli --engine ollama "Hello world"                     # TranslateGemma 4B
    python -m app.cli --engine nllb --model ../models/nllb-200-distilled-600M-ct2-int8 "Hello world"
    python -m app.cli --engine nllb --file tests/data/benchmark_subtitles.txt --show-stats
    python -m app.cli --engine mock --subtitles input.srt --show-stats   # Phase 2 mode
    python -m app.cli --engine mock --transcribe sample.wav        # Phase 5
    python -m app.cli --engine ollama --interactive

Exit codes: 0 OK, 10 engine/backend unavailable, 11 translation failed,
12 invalid input/configuration.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence

from .core.config import load_config
from .core.errors import ConfigError, EngineNotAvailableError, TranslationFailedError
from .core.factory import SUPPORTED_ENGINES, create_engine
from .utils.lang_codes import normalize_language

logger = logging.getLogger("ypt.cli")

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_ENGINE_UNAVAILABLE = 10
EXIT_TRANSLATION_FAILED = 11
EXIT_INVALID_INPUT = 12


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ypt",
        description="PersianFlow: local English -> Persian translation",
    )
    parser.add_argument("text", nargs="*", help="text to translate (in quotes)")
    parser.add_argument("--engine", choices=SUPPORTED_ENGINES, default=None,
                        help="translation engine (default: from config, else 'ollama')")
    parser.add_argument("--model", help="model id for Ollama, or model directory for NLLB")
    parser.add_argument("--config", help="path to a JSON config file (default: backend/config.json)")
    parser.add_argument("--source", default=None, help="source language code (default: en)")
    parser.add_argument("--target", default=None, help="target language code (default: fa)")
    parser.add_argument("--file", help="translate each non-empty line of this file (subtitle segments)")
    parser.add_argument("--subtitles", metavar="PATH",
                        help="translate an SRT/VTT subtitle file (Phase 2 mode: "
                             "timestamps preserved, contextual grouping); "
                             "writes the translated subtitle file to stdout")
    parser.add_argument("--transcribe", metavar="PATH",
                        help="transcribe a WAV file to cues, translate them, and "
                             "write a VTT subtitle file to stdout (Phase 5 audio mode)")
    parser.add_argument("--asr", choices=("whisper", "mock"), default=None,
                        help="ASR engine for --transcribe (default: the "
                             "asr.engine config value)")
    parser.add_argument("--subtitle-format", choices=("auto", "srt", "vtt"),
                        default="auto", help="subtitle format (default: auto-detect)")
    parser.add_argument("--workers", type=int, default=1,
                        help="parallel translation workers in --subtitles mode (default: 1)")
    parser.add_argument("--interactive", action="store_true",
                        help="interactive mode: type lines, get translations")
    parser.add_argument("--context", default=None,
                        help="optional context (previously translated lines) for the engine")
    parser.add_argument("--ollama-url", default=None,
                        help="Ollama server URL (default: http://localhost:11434)")
    parser.add_argument("--threads", type=int, default=None,
                        help="CPU thread hint passed to the engine")
    parser.add_argument("--prompt-version", default=None,
                        help="prompt template version (v1 = official TranslateGemma, v2 = subtitle-tuned)")
    parser.add_argument("--custom-prompt-file", default=None,
                        help="load a custom prompt template from a file")
    parser.add_argument("--batch-size", type=int, default=None,
                        help="segments per batch in file mode (default: from config)")
    parser.add_argument("--show-stats", action="store_true",
                        help="print latency/throughput stats to stderr")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    return parser


def _chunks(items: List, size: int):
    size = max(1, int(size))
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _transcribe_audio(asr_engine, translation_engine, path: str,
                      source: str, target: str):
    """Phase 5 pipeline: WAV -> ASR segments -> translations -> VTT."""
    from .asr.audio import AudioFormatError, wav_bytes_to_16k_mono
    from .subtitles import SubtitleCue, write

    raw = Path(path).read_bytes()
    try:
        samples = wav_bytes_to_16k_mono(raw)
    except AudioFormatError as exc:
        raise ValueError(f"cannot read audio file: {exc}") from exc
    segments = asr_engine.transcribe(samples.tolist(), 16_000, 0.0)
    if not segments:
        return "", {"mode": "transcribe", "segments": 0}
    texts = [seg.text for seg in segments]
    translated = translation_engine.translate_batch(texts, source, target)
    cues = [SubtitleCue(index=i + 1, start_ms=int(seg.start * 1000),
                        end_ms=int(seg.end * 1000), text=tr)
            for i, (seg, tr) in enumerate(zip(segments, translated))]
    stats = {"mode": "transcribe", "segments": len(segments),
             "audio_seconds": round(len(samples) / 16_000.0, 3),
             "asr_engine": asr_engine.name}
    return write(cues, "vtt"), stats


def _translate_subtitles(engine, path: str, fmt: str, source: str,
                          target: str, workers: int):
    """Translate an SRT/VTT file; timestamps and cue indexes are preserved."""
    from .subtitles import SubtitleParseError, SubtitleTranslationService, parse, write

    content = Path(path).read_text(encoding="utf-8")
    started = time.perf_counter()
    try:
        cues = parse(content, fmt)
    except SubtitleParseError as exc:
        raise ValueError(f"cannot parse subtitle file: {exc}") from exc
    service = SubtitleTranslationService(engine)
    translated, stats = service.translate_cues(cues, source, target,
                                               workers=max(1, workers))
    out_fmt = fmt if fmt in ("srt", "vtt") else "srt"
    output = write(translated, out_fmt)
    stats.update({"mode": "subtitles", "format": out_fmt,
                  "seconds": round(time.perf_counter() - started, 3)})
    return output, stats


def _translate_file(engine, path: str, source: str, target: str, batch_size: int):
    """Translate every non-empty line; blank lines are preserved as blank."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    outputs = [""] * len(lines)
    indices = [i for i, line in enumerate(lines) if line.strip()]
    started = time.perf_counter()
    for index_chunk in _chunks(indices, batch_size):
        texts = [lines[i] for i in index_chunk]
        translated = engine.translate_batch(texts, source, target)
        for i, output in zip(index_chunk, translated):
            outputs[i] = output
    elapsed = time.perf_counter() - started
    stats = {"mode": "file", "lines": len(lines), "segments": len(indices),
             "seconds": round(elapsed, 3)}
    return outputs, stats


def _run_interactive(engine, source: str, target: str, show_stats: bool) -> dict:
    print("Interactive mode: type English text and press Enter "
          "(empty line or Ctrl+C exits).", file=sys.stderr)
    while True:
        try:
            line = input("en> ")
        except (KeyboardInterrupt, EOFError):
            print("", file=sys.stderr)
            return {"mode": "interactive"}
        if not line.strip():
            return {"mode": "interactive"}
        started = time.perf_counter()
        try:
            result = engine.translate(line, source, target)
        except (EngineNotAvailableError, TranslationFailedError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            continue
        print(result)
        if show_stats:
            latency_ms = (time.perf_counter() - started) * 1000.0
            print(f"STATS latency_ms={latency_ms:.0f}", file=sys.stderr)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if not (args.text or args.file or args.subtitles or args.transcribe
            or args.interactive):
        print("error: provide text, --file, --subtitles, --transcribe "
              "or --interactive", file=sys.stderr)
        return EXIT_INVALID_INPUT
    if sum(bool(x) for x in (args.text, args.file, args.subtitles,
                            args.transcribe)) > 1:
        print("error: use only one of text, --file, --subtitles or --transcribe",
              file=sys.stderr)
        return EXIT_INVALID_INPUT
    if args.workers < 1:
        print("invalid input: --workers must be >= 1", file=sys.stderr)
        return EXIT_INVALID_INPUT

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    source = args.source or config.source_language
    target = args.target or config.target_language
    batch_size = args.batch_size or config.limits.batch_size

    try:
        normalize_language(source)
        normalize_language(target)
    except ValueError as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    try:
        engine = create_engine(
            args.engine, config,
            model=args.model, prompt_version=args.prompt_version,
            custom_prompt_file=args.custom_prompt_file,
            ollama_url=args.ollama_url, threads=args.threads,
        )
    except (ValueError, ConfigError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_INVALID_INPUT

    started = time.perf_counter()
    try:
        engine.load()
    except EngineNotAvailableError as exc:
        print(f"engine unavailable: {exc}", file=sys.stderr)
        return EXIT_ENGINE_UNAVAILABLE
    load_seconds = time.perf_counter() - started

    asr_engine = None
    if args.transcribe:
        from .asr import create_asr_engine
        from .asr.base import AsrNotAvailableError
        try:
            asr_engine = create_asr_engine(args.asr, config)
            asr_engine.load()
        except (ValueError, ConfigError) as exc:
            print(str(exc), file=sys.stderr)
            return EXIT_INVALID_INPUT
        except AsrNotAvailableError as exc:
            print(f"ASR engine unavailable: {exc}", file=sys.stderr)
            return EXIT_ENGINE_UNAVAILABLE

    started = time.perf_counter()
    try:
        if args.interactive:
            stats = _run_interactive(engine, source, target, args.show_stats)
        elif args.transcribe:
            output, stats = _transcribe_audio(
                asr_engine, engine, args.transcribe, source, target)
            print(output, end="")
        elif args.subtitles:
            output, stats = _translate_subtitles(
                engine, args.subtitles, args.subtitle_format, source,
                target, args.workers)
            print(output, end="")
        elif args.file:
            outputs, stats = _translate_file(engine, args.file, source, target, batch_size)
            for line in outputs:
                print(line)
        else:
            text = " ".join(args.text)
            print(engine.translate(text, source, target, context=args.context))
            stats = {"mode": "single", "segments": 1}
    except EngineNotAvailableError as exc:
        print(f"engine unavailable: {exc}", file=sys.stderr)
        return EXIT_ENGINE_UNAVAILABLE
    except TranslationFailedError as exc:
        print(f"translation failed: {exc}", file=sys.stderr)
        return EXIT_TRANSLATION_FAILED
    except ValueError as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    if args.show_stats and stats.get("mode") != "interactive":
        elapsed = time.perf_counter() - started
        info = engine.info()
        parts = [f"engine={info.get('engine')}", f"model={info.get('model')}",
                 f"load_seconds={load_seconds:.2f}",
                 f"translate_seconds={elapsed:.3f}"]
        for key in ("lines", "segments", "cues", "groups", "cache_hits",
                    "workers", "audio_seconds", "asr_engine"):
            if key in stats:
                parts.append(f"{key}={stats[key]}")
        if stats.get("segments"):
            parts.append(f"avg_latency_ms={elapsed * 1000.0 / stats['segments']:.0f}")
        print("STATS " + " ".join(parts), file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
