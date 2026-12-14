"""Phase 5 server tests: /api/asr, /api/transcribe (WAV), /ws/transcribe.

All offline (mock ASR + mock translation). The synthesized WAV carries a
known speech/silence pattern, so transcript timestamps are verifiable.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.asr.audio import (PCM_SAMPLE_RATE, float32_to_int16,
                           make_speech_pattern, make_tone, make_silence)
from app.core.config import AppConfig, AsrSettings
from app.asr.mock_engine import MockAsrEngine
from app.server.main import create_app


@pytest.fixture()
def client():
    app = create_app(AppConfig(default_engine="mock"))
    return TestClient(app)


@pytest.fixture()
def wav_two_speech_runs() -> bytes:
    """2 s speech, 1 s silence, 3 s speech -> two segments at [0,2] and [3,6]."""
    audio = make_speech_pattern([(2.0, 1.0), (3.0, 0.5)])
    pcm = float32_to_int16(audio)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(PCM_SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# GET /api/asr                                                                  #
# --------------------------------------------------------------------------- #
def test_asr_listing(client):
    body = client.get("/api/asr").json()
    names = [e["name"] for e in body["engines"]]
    assert names == ["mock", "whisper"]
    assert body["default_engine"] == "whisper"


# --------------------------------------------------------------------------- #
# POST /api/transcribe (file mode)                                              #
# --------------------------------------------------------------------------- #
def test_transcribe_file_returns_correct_timestamps(client, wav_two_speech_runs):
    resp = client.post("/api/transcribe",
                       files={"file": ("sample.wav", wav_two_speech_runs,
                                      "audio/wav")},
                       data={"asr": "mock"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["engine"] == "mock"
    assert body["count"] == 2
    assert body["duration"] == pytest.approx(6.5, abs=0.05)
    s1, s2 = body["segments"]
    assert s1["start"] == pytest.approx(0.0, abs=0.15)
    assert s1["end"] == pytest.approx(2.0, abs=0.15)
    assert s2["start"] == pytest.approx(3.0, abs=0.15)
    assert s2["end"] == pytest.approx(6.0, abs=0.15)
    assert s1["text"].strip()


def test_transcribe_file_with_translation(client, wav_two_speech_runs):
    resp = client.post("/api/transcribe",
                       files={"file": ("sample.wav", wav_two_speech_runs,
                                      "audio/wav")},
                       data={"asr": "mock", "translate": "true",
                             "engine": "mock"})
    body = resp.json()
    assert body["translate"] is True
    for seg in body["segments"]:
        assert "translation" in seg
        assert seg["translation"].strip()


def test_transcribe_json_base64(client, wav_two_speech_runs):
    payload = {"wav_base64": base64.b64encode(wav_two_speech_runs).decode(),
               "asr": "mock"}
    resp = client.post("/api/transcribe", json=payload)
    assert resp.status_code == 200
    assert resp.json()["count"] == 2


def test_transcribe_needs_file(client):
    resp = client.post("/api/transcribe", json={})
    assert resp.status_code == 400


def test_transcribe_rejects_invalid_wav(client):
    resp = client.post("/api/transcribe",
                       files={"file": ("bad.wav", b"not a wav", "audio/wav")},
                       data={"asr": "mock"})
    assert resp.status_code == 422


def test_transcribe_unknown_asr_engine(client, wav_two_speech_runs):
    resp = client.post("/api/transcribe",
                       files={"file": ("s.wav", wav_two_speech_runs,
                                       "audio/wav")},
                       data={"asr": "nope"})
    assert resp.status_code == 400


def test_transcribe_oversized_audio_413():
    app = create_app(AppConfig(default_engine="mock",
                               asr=AsrSettings(max_audio_mb=0)))
    c = TestClient(app)
    audio = float32_to_int16(make_tone(2.0))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(PCM_SAMPLE_RATE)
        w.writeframes(audio.tobytes())
    resp = c.post("/api/transcribe",
                  files={"file": ("big.wav", buf.getvalue(), "audio/wav")},
                  data={"asr": "mock"})
    assert resp.status_code == 413


# --------------------------------------------------------------------------- #
# WS /ws/transcribe                                                             #
# --------------------------------------------------------------------------- #
def _pcm_bytes(pattern) -> bytes:
    return float32_to_int16(make_speech_pattern(pattern)).tobytes()


def _send_in_frames(ws, blob: bytes, frame_bytes: int = 4000):
    for i in range(0, len(blob) - frame_bytes + 1, frame_bytes):
        ws.send_bytes(blob[i:i + frame_bytes])
    # allow the server to keep up between batches
    time.sleep(0.01)


def test_low_level_pcm_noise_is_silence(client):
    with client.websocket_connect('/ws/transcribe') as ws:
        ws.send_json({'type': 'start', 'asr': 'mock'})
        assert ws.receive_json()['type'] == 'started'
        ws.send_bytes(np.full(16000, 10, dtype=np.int16).tobytes())
        ws.send_json({'type': 'stop'})
        assert ws.receive_json()['type'] == 'done'


def test_ws_transcribe_full_flow(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "asr": "mock"})
        started = ws.receive_json()
        assert started["type"] == "started"
        assert started["asr"] == "mock"
        assert started["queue_frames"] == 64

        # speech 2s -> silence 1s closes the first chunk
        _send_in_frames(ws, _pcm_bytes([(2.0, 1.0)]))
        # speech 3s -> silence 0.5s closes the second chunk
        _send_in_frames(ws, _pcm_bytes([(3.0, 0.6)]))
        ws.send_json({"type": "stop"})

        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "done":
                break

        segments = [m for m in messages if m["type"] == "segment"]
        assert len(segments) == 2
        s1, s2 = segments
        assert s1["start"] == pytest.approx(0.0, abs=0.3)
        assert s1["end"] == pytest.approx(2.0, abs=0.3)
        assert s2["start"] == pytest.approx(3.0, abs=0.3)
        assert s2["end"] == pytest.approx(6.0, abs=0.3)

        done = messages[-1]
        assert done["type"] == "done"
        assert done["segments"] == 2
        assert done["chunks"] >= 2
        assert done["audio_seconds"] == pytest.approx(6.6, abs=0.5)
        assert done["dropped_frames"] == 0


def test_ws_transcribe_with_translation(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "asr": "mock", "translate": True,
                      "engine": "mock"})
        started = ws.receive_json()
        assert started["type"] == "started"
        assert started["translate"] is True

        _send_in_frames(ws, _pcm_bytes([(1.5, 1.0)]))
        ws.send_json({"type": "stop"})

        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "done":
                break
        segments = [m for m in messages if m["type"] == "segment"]
        assert segments
        assert all("translation" in s for s in segments)
        assert all(s["translation"].strip() for s in segments)


def test_ws_transcribe_rejects_missing_start(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "hello"})
        error = ws.receive_json()
        assert error["type"] == "error"


def test_ws_transcribe_rejects_unknown_asr(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "asr": "unknown"})
        error = ws.receive_json()
        assert error["type"] == "error"
        assert "Unknown ASR engine" in error["detail"]


def test_ws_transcribe_rejects_bad_sample_rate(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "asr": "mock",
                      "sample_rate": 1, "channels": 1})
        error = ws.receive_json()
        assert error["type"] == "error"


def test_ws_transcribe_ignores_odd_sized_frames(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "asr": "mock"})
        ws.receive_json()                      # started
        ws.send_bytes(b"\x01")                 # odd length: ignored
        ws.send_json({"type": "stop"})
        done = ws.receive_json()
        assert done["type"] == "done"
        assert done["segments"] == 0


class _SlowAsr(MockAsrEngine):
    """Mock ASR that takes 60 ms per chunk: forces queue overflow."""

    def transcribe(self, samples, sample_rate, offset=0.0):
        time.sleep(0.06)
        return super().transcribe(samples, sample_rate, offset)


def test_ws_transcribe_backpressure_warns_when_overfed():
    """Acceptance: bounded queues with backpressure. A slow ASR + fast input
    produces backpressure messages and drops frames instead of growing."""
    app = create_app(AppConfig(default_engine="mock",
                               asr=AsrSettings(queue_frames=2)))
    # swap in the slow engine
    app.state.asr_registry._engines["mock"] = _SlowAsr()
    client = TestClient(app)

    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "asr": "mock"})
        ws.receive_json()
        # blast 20 speech/silence pairs (15 s; each 0.5 s gap exceeds the
        # 360 ms hangover so every pair closes a chunk): each closed chunk
        # stalls the processor 60 ms, so the 2-frame queue overflows while
        # the client keeps pushing.
        blob = float32_to_int16(
            make_speech_pattern([(0.25, 0.5)] * 20)).tobytes()
        for i in range(0, len(blob), 2000):
            ws.send_bytes(blob[i:i + 2000])
        ws.send_json({"type": "stop"})

        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "done":
                break

        bp = [m for m in messages if m["type"] == "backpressure"]
        done = messages[-1]
        assert done["type"] == "done"
        assert done["dropped_frames"] > 0
        assert bp, "expected at least one backpressure warning"
        assert all(m["dropped"] > 0 for m in bp)
