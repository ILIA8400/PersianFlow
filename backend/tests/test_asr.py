"""Phase 5 tests: ASR engines, audio utilities, VAD chunking, backpressure.

Everything runs offline — the mock ASR engine uses a genuine energy VAD over
synthesized audio, so timestamps are deterministic and verifiable.
"""
from __future__ import annotations

import asyncio
import io
import math
import wave

import numpy as np
import pytest

from app.asr.audio import (PCM_SAMPLE_RATE, decode_wav, downmix_to_mono,
                           float32_to_int16, int16_to_float32, make_silence,
                           make_speech_pattern, make_tone, resample_linear,
                           to_16k_mono, wav_bytes_to_16k_mono)
from app.asr.base import AsrNotAvailableError, AsrSegment
from app.asr.factory import create_asr_engine
from app.asr.mock_engine import MockAsrEngine, energy_vad_segments
from app.asr.stream import AsrStreamSession, BoundedQueue, VADChunker
from app.asr.whisper_engine import FasterWhisperEngine


def test_whisper_chunk_offset_is_applied_once():
    from types import SimpleNamespace
    engine = FasterWhisperEngine()
    segment = SimpleNamespace(start=1.0, end=2.5, text='Test')
    tail = SimpleNamespace(start=2.5, end=3.0, text='//')
    late = SimpleNamespace(start=4.0, end=5.0, text='late')
    engine._model = SimpleNamespace(transcribe=lambda *a, **kw: ([segment, tail, late], None))
    cue, = engine.transcribe([0.1] * 48000, 16000, offset=120.0)
    assert (cue.start, cue.end) == (121.0, 122.5)
from app.core.config import AppConfig


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(
        coro) if False else asyncio.run(coro)


# --------------------------------------------------------------------------- #
# audio utilities                                                              #
# --------------------------------------------------------------------------- #
def test_int16_float32_round_trip():
    # -32768 -> -1.0 -> clip*32767 = -32767: the standard 1-LSB asymmetry
    pcm = np.array([-32768, -100, 0, 100, 32767], dtype=np.int16)
    back = float32_to_int16(int16_to_float32(pcm))
    assert np.abs(back.astype(int) - pcm.astype(int)).max() <= 1
    assert back[2] == 0


def test_downmix_stereo():
    # interleaved [L,R] frames: (100,200) -> 150, (200,300) -> 250
    stereo = np.array([100, 200, 200, 300], dtype=np.int16)
    mono = downmix_to_mono(stereo, channels=2)
    assert mono.tolist() == [150, 250]


def test_resample_48k_to_16k_length():
    samples = make_tone(1.0, rate=48_000)
    out = resample_linear(samples, 48_000)
    assert len(out) == PCM_SAMPLE_RATE
    assert abs(out.max() - 0.8) < 0.05  # amplitude preserved


def _wav_bytes(samples: np.ndarray, rate: int = PCM_SAMPLE_RATE,
               channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def test_decode_wav_mono():
    tone = float32_to_int16(make_tone(0.5))
    decoded = decode_wav(_wav_bytes(tone))
    assert decoded.sample_rate == PCM_SAMPLE_RATE
    assert decoded.channels == 1
    assert decoded.duration == pytest.approx(0.5, abs=1e-3)
    # round trip back to float32
    assert np.allclose(int16_to_float32(tone), decoded.samples, atol=1e-4)


def test_decode_wav_stereo_44100_normalizes():
    # 1 s of stereo 44.1 kHz: 44100 frames x 2 channels
    stereo = np.array([100, 200] * 44_100, dtype=np.int16)
    decoded = decode_wav(_wav_bytes(stereo, rate=44_100, channels=2))
    assert decoded.channels == 2
    assert decoded.sample_rate == 44_100
    mono16k = wav_bytes_to_16k_mono(_wav_bytes(stereo, rate=44_100, channels=2))
    assert len(mono16k) == PCM_SAMPLE_RATE


def test_decode_wav_rejects_garbage():
    with pytest.raises(Exception):
        decode_wav(b"RIFF-not-a-wav-at-all")


def test_decode_wav_rejects_empty():
    with pytest.raises(Exception):
        decode_wav(_wav_bytes(np.array([], dtype=np.int16)))


def test_wav_bytes_to_16k_mono_rate():
    tone = float32_to_int16(make_tone(1.0, rate=8_000))
    out = wav_bytes_to_16k_mono(_wav_bytes(tone, rate=8_000))
    assert len(out) == PCM_SAMPLE_RATE


# --------------------------------------------------------------------------- #
# energy VAD                                                                    #
# --------------------------------------------------------------------------- #
def test_energy_vad_finds_speech_runs():
    audio = make_speech_pattern([(2.0, 1.0), (3.0, 0.5)])
    runs = energy_vad_segments(audio)
    assert len(runs) == 2
    (s1, e1), (s2, e2) = runs
    assert s1 == pytest.approx(0.0, abs=0.15)
    assert e1 == pytest.approx(2.0, abs=0.15)
    assert s2 == pytest.approx(3.0, abs=0.15)
    assert e2 == pytest.approx(6.0, abs=0.15)


def test_energy_vad_silence_only():
    assert energy_vad_segments(make_silence(5.0)) == []


# --------------------------------------------------------------------------- #
# mock ASR engine                                                               #
# --------------------------------------------------------------------------- #
def test_mock_engine_lifecycle():
    eng = MockAsrEngine()
    assert not eng.is_loaded()
    eng.load()
    assert eng.is_loaded()
    eng.unload()
    assert not eng.is_loaded()


def test_mock_engine_timestamps_follow_pattern():
    eng = create_asr_engine("mock", AppConfig())
    eng.load()
    audio = make_speech_pattern([(1.0, 0.6), (2.0, 0.4)])
    segs = eng.transcribe(audio.tolist(), PCM_SAMPLE_RATE)
    assert len(segs) == 2
    assert segs[0].start == pytest.approx(0.0, abs=0.1)
    assert segs[0].end == pytest.approx(1.0, abs=0.1)
    assert segs[1].start == pytest.approx(1.6, abs=0.1)
    assert segs[1].end == pytest.approx(3.6, abs=0.1)
    assert all(s.text.strip() for s in segs)


def test_mock_engine_offset_shifts_times():
    eng = MockAsrEngine()
    eng.load()
    audio = make_tone(1.0)
    segs = eng.transcribe(audio.tolist(), PCM_SAMPLE_RATE, offset=42.0)
    assert segs[0].start == pytest.approx(42.0, abs=0.1)
    assert segs[0].end == pytest.approx(43.0, abs=0.1)


def test_unknown_asr_engine_rejected():
    with pytest.raises(ValueError):
        create_asr_engine("whisperx", AppConfig())


def test_asr_segment_validation():
    with pytest.raises(ValueError):
        AsrSegment(start=2.0, end=1.0, text="x")
    with pytest.raises(ValueError):
        AsrSegment(start=0.0, end=1.0, text="   ")


# --------------------------------------------------------------------------- #
# VAD chunker: bounded live chunking                                            #
# --------------------------------------------------------------------------- #
def test_chunker_closes_on_silence_hangover():
    ch = VADChunker()
    closed = ch.feed(make_speech_pattern([(1.0, 1.0)]))
    assert len(closed) == 1
    audio, start, end = closed[0]
    assert start == pytest.approx(0.0, abs=0.25)  # includes 0.2s pre-roll
    assert end == pytest.approx(1.0, abs=0.1)
    # audio carries the speech plus the hangover tail (closed at ~1.36 s)
    assert len(audio) <= int(1.4 * PCM_SAMPLE_RATE)


def test_chunker_splits_long_speech_at_cap():
    ch = VADChunker(max_chunk_seconds=2.0)
    closed = ch.feed(make_tone(6.0))   # one continuous 6 s "speech" burst
    closed += ch.flush()               # the still-open tail chunk
    assert len(closed) == 3
    for audio, start, end in closed:
        assert end - start <= 2.05
    # timestamps advance monotonically and cover the full run
    assert closed[0][1] == pytest.approx(0.0, abs=0.25)
    assert closed[-1][2] == pytest.approx(6.0, abs=0.1)


def test_chunker_memory_stays_bounded_over_long_stream():
    """Acceptance: no unbounded memory growth during long playback."""
    ch = VADChunker(max_chunk_seconds=4.0)
    peak = 0.0
    for _ in range(60):  # 60 x 2s tone = 2 minutes of speech
        ch.feed(make_tone(2.0))
        peak = max(peak, ch.buffered_seconds)
    assert peak <= 4.0 + 0.4  # cap + pre-roll, independent of stream length


def test_chunker_flush_closes_open_chunk():
    ch = VADChunker()
    assert ch.feed(make_tone(1.0)) == []       # speech still open
    tail = ch.flush()
    assert len(tail) == 1
    _, start, end = tail[0]
    assert start == pytest.approx(0.0, abs=0.25)
    assert end == pytest.approx(1.0, abs=0.1)


def test_chunker_preroll_records_audio_before_onset():
    ch = VADChunker(preroll_seconds=0.2)
    ch.feed(make_silence(1.0))     # fills the pre-roll ring
    closed = ch.feed(make_tone(1.0))
    assert len(closed) == 0         # still open (no hangover silence yet)
    closed = ch.feed(make_silence(0.5))
    assert len(closed) == 1
    audio, start, end = closed[0]
    # chunk starts ~0.2s before the tone began at t=1.0
    assert start == pytest.approx(0.8, abs=0.15)
    assert end == pytest.approx(2.0, abs=0.1)
    assert len(audio) >= int(1.2 * PCM_SAMPLE_RATE)  # includes pre-roll


# --------------------------------------------------------------------------- #
# bounded queue (backpressure)                                                  #
# --------------------------------------------------------------------------- #
def test_bounded_queue_drop_oldest_on_overflow():
    q = BoundedQueue(maxsize=3)
    assert q.put_nowait(1) is True
    assert q.put_nowait(2) is True
    assert q.put_nowait(3) is True
    assert q.put_nowait(4) is False          # full: oldest (1) evicted
    assert q.dropped == 1
    assert q.maxsize == 3
    assert q.get_nowait() == 2
    assert q.get_nowait() == 3
    assert q.get_nowait() == 4


def test_bounded_queue_async_get():
    async def scenario():
        q = BoundedQueue(maxsize=2)
        q.put_nowait("a")
        return await q.get()
    assert asyncio.run(scenario()) == "a"


# --------------------------------------------------------------------------- #
# stream session                                                                #
# --------------------------------------------------------------------------- #
def test_session_normalizes_48k_stereo_input():
    eng = MockAsrEngine()
    eng.load()
    session = AsrStreamSession(eng)
    # 1 s of 48 kHz stereo tone delivered as interleaved int16 stereo
    stereo = np.column_stack([make_tone(1.0, rate=48_000)] * 2).reshape(-1)
    pcm = float32_to_int16(stereo)
    chunks = session.feed_pcm(pcm, 48_000, channels=2)
    assert session.total_samples == pytest.approx(PCM_SAMPLE_RATE, rel=0.01)
    assert len(chunks) == 0        # speech still open at stream end
    tail = session.flush()
    assert len(tail) == 1

    async def run():
        return await session.transcribe_chunk(*tail[0])
    segs = _run(run())
    assert segs[0].start == pytest.approx(0.0, abs=0.2)
    assert segs[0].end == pytest.approx(1.0, abs=0.1)
    assert session.transcribed_chunks == 1


def test_session_emits_segments_across_gaps():
    eng = MockAsrEngine()
    eng.load()
    session = AsrStreamSession(eng)
    audio = make_speech_pattern([(1.0, 0.8), (1.0, 0.8)])
    chunks = session.feed_pcm(float32_to_int16(audio), PCM_SAMPLE_RATE)
    assert len(chunks) == 2

    async def run():
        out = []
        for c in chunks:
            out.extend(await session.transcribe_chunk(*c))
        return out
    segs = _run(run())
    assert len(segs) == 2
    assert segs[1].start - segs[0].end == pytest.approx(0.8, abs=0.2)
