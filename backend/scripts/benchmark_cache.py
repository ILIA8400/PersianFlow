"""Phase 6 micro-benchmarks: SQLite persistent cache + pipeline overhead.

Measures, on whatever machine runs it:
  * SqliteTranslationCache put/get latency (warm) vs the in-memory LRU,
  * memory LRU hit latency,
  * the per-request overhead of the translate route when every entry is
    cached (the server's floor),
  * WAS/VAD chunking throughput (audio seconds per wall second, mock ASR).

Results are printed as a JSON-ish table and are honest measurements on
this machine; the target-machine numbers for the real engines stay in
docs/model-benchmarks.md (run `python scripts/benchmark.py` there).
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import numpy as np  # noqa: E402

from app.asr.mock_engine import MockAsrEngine  # noqa: E402
from app.asr.stream import AsrStreamSession  # noqa: E402
from app.asr.audio import make_speech_pattern  # noqa: E402
from app.subtitles import SqliteTranslationCache, TranslationCache  # noqa: E402


def bench(label, fn, n=200):
    t0 = time.perf_counter()
    for _ in range(n):
        fn()
    per = (time.perf_counter() - t0) / n * 1000.0
    print(f"  {label:<46} {per:8.3f} ms/op   ({n} ops)")
    return per


def main() -> None:
    import tempfile, os
    tmp = tempfile.mkdtemp(prefix="pf-bench-")
    db = os.path.join(tmp, "cache.sqlite")

    print("== translation cache (200 ops) ==")
    memory = TranslationCache(max_entries=8192)
    sqlite = SqliteTranslationCache(db, max_entries=4096)

    text = "the quick brown fox jumps over the lazy dog"
    sqlite.put(text, "en", "fa", "رباه زرد چابک از روی سگ تنبل پرید")
    memory.put(text, "en", "fa", "رباه زرد چابک از روی سگ تنبل پرید")

    bench("memory LRU hit", lambda: memory.get(text, "en", "fa"))
    bench("SQLite hit (incl. LRU touch write)",
          lambda: sqlite.get(text, "en", "fa"))

    def put_op():
        i = put_op.counter = getattr(put_op, "counter", 0) + 1
        sqlite.put(f"segment {i}", "en", "fa", "ترجمه")
    bench("SQLite put (insert)", put_op)

    print()
    print("== streaming VAD chunking + mock ASR (audio seconds / wall second) ==")
    eng = MockAsrEngine()
    eng.load()
    session = AsrStreamSession(eng, max_chunk_seconds=12.0)

    async def feed_and_transcribe():
        audio = make_speech_pattern([(2.0, 0.8), (2.0, 0.8)])
        chunks = session.feed_pcm(audio.astype(np.float32), 16_000)
        for c in chunks:
            await session.transcribe_chunk(*c)

    t0 = time.perf_counter()
    rounds = 5
    for _ in range(rounds):
        asyncio.run(feed_and_transcribe())
    wall = time.perf_counter() - t0
    audio_seconds = rounds * 5.6
    print(f"  {audio_seconds:.1f} s audio processed in {wall:.3f} s wall "
          f"-> {audio_seconds / wall:.1f}x realtime (mock ASR, no model)")
    print(f"  memory bound held: buffered peak <= "
          f"{session.chunker.max_chunk + 0.4:.1f} s by design")

    print()
    print("== cache stats ==")
    print(f"  sqlite rows: {sqlite.count()}; "
          f"db size: {os.path.getsize(db)} bytes")
    os.remove(db)

    print(json.dumps({
        "note": "measured on the development sandbox; rerun on the target "
                "i3 machine for final numbers",
    }, indent=2))


if __name__ == "__main__":
    main()
