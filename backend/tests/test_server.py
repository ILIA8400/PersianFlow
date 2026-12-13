"""Phase 3 tests: local FastAPI server (REST + WebSocket).

All offline: the app is built with the mock engine, so no model, no network.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import AppConfig
from app.server.main import create_app

SRT_SAMPLE = (
    "1\n"
    "00:00:01,000 --> 00:00:03,000\n"
    "Hello world\n"
    "\n"
    "2\n"
    "00:00:04,000 --> 00:00:06,500\n"
    "Second line here\n"
)


@pytest.fixture()
def client():
    app = create_app(AppConfig(default_engine="mock"))
    return TestClient(app)


# --------------------------------------------------------------------------- #
# health + models                                                              #
# --------------------------------------------------------------------------- #
def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert "mock" in body["engines"]
    assert body["default_engine"] == "mock"


def test_models_lists_all_engines_with_load_state(client):
    body = client.get("/api/models").json()
    names = [e["name"] for e in body["engines"]]
    assert names == ["mock", "nllb", "ollama"]
    assert all(e["loaded"] is False for e in body["engines"])
    mock_entry = body["engines"][0]
    assert mock_entry["active_default"] is True
    assert mock_entry["description"]  # human-readable hint present


# --------------------------------------------------------------------------- #
# single-sentence translation                                                  #
# --------------------------------------------------------------------------- #
def test_translate_single_text(client):
    resp = client.post("/api/translate", json={"text": "Hello world"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["translation"] == "\u0633\u0644\u0627\u0645 \u062f\u0646\u06cc\u0627"   # mock phrase book
    assert body["engine"] == "mock"
    assert body["cached"] is False

    second = client.post("/api/translate", json={"text": "Hello world"})
    assert second.json()["cached"] is True      # served from the cache


def test_translate_rejects_empty_text(client):
    resp = client.post("/api/translate", json={"text": "   "})
    assert resp.status_code == 400


def test_translate_rejects_invalid_body(client):
    resp = client.post("/api/translate", content="not json",
                       headers={"content-type": "text/plain"})
    assert resp.status_code == 400


def test_translate_unknown_engine_is_400(client):
    resp = client.post("/api/translate",
                       json={"text": "Hi", "engine": "does-not-exist"})
    assert resp.status_code == 400
    assert "does-not-exist" in resp.json()["detail"]


# --------------------------------------------------------------------------- #
# subtitle translation                                                         #
# --------------------------------------------------------------------------- #
def test_translate_subtitles_srt_roundtrip(client):
    resp = client.post("/api/translate/subtitles",
                       json={"content": SRT_SAMPLE, "format": "srt"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["format"] == "srt"
    assert body["engine"] == "mock"
    assert body["stats"]["cues"] == 2
    # timestamps are preserved exactly
    assert "00:00:01,000 --> 00:00:03,000" in body["content"]
    assert "00:00:04,000 --> 00:00:06,500" in body["content"]
    assert len(body["cues"]) == 2
    assert all(c["text"] for c in body["cues"])


def test_translate_subtitles_rejects_garbage(client):
    resp = client.post("/api/translate/subtitles",
                       json={"content": "no timings at all"})
    assert resp.status_code == 422


# --------------------------------------------------------------------------- #
# sessions                                                                     #
# --------------------------------------------------------------------------- #
def test_session_store_roundtrip(client):
    created = client.post("/api/subtitles/sessions",
                          json={"content": SRT_SAMPLE, "format": "srt"})
    assert created.status_code == 200
    session_id = created.json()["session_id"]
    assert created.json()["count"] == 2

    fetched = client.get(f"/api/subtitles/sessions/{session_id}")
    assert fetched.status_code == 200
    cues = fetched.json()["cues"]
    assert [(c["start_ms"], c["end_ms"]) for c in cues] == \
        [(1000, 3000), (4000, 6500)]


def test_unknown_session_is_404(client):
    resp = client.get("/api/subtitles/sessions/does-not-exist")
    assert resp.status_code == 404


# --------------------------------------------------------------------------- #
# WebSocket progressive translation                                             #
# --------------------------------------------------------------------------- #
def test_ws_subtitles_translates_with_progress(client):
    with client.websocket_connect("/ws/subtitles") as ws:
        ws.send_json({"content": SRT_SAMPLE, "format": "srt"})
        first = ws.receive_json()
        assert first["type"] == "progress"
        assert first["done"] == 0

        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "done":
                break
        assert messages[-2]["type"] == "cues"
        assert len(messages[-2]["cues"]) == 2
        assert all(c["text"] for c in messages[-2]["cues"])
        assert messages[-1]["count"] == 2
        assert "session_id" in messages[-1]


def test_ws_subtitles_replays_session(client):
    with client.websocket_connect("/ws/subtitles") as ws:
        ws.send_json({"content": SRT_SAMPLE, "format": "srt"})
        done = None
        while True:
            done = ws.receive_json()
            if done["type"] == "done":
                break
        session_id = done["session_id"]

    with client.websocket_connect("/ws/subtitles") as ws:
        ws.send_json({"session_id": session_id})
        cues_msg = ws.receive_json()
        assert cues_msg["type"] == "cues"
        assert len(cues_msg["cues"]) == 2
        end = ws.receive_json()
        assert end["type"] == "done"


def test_ws_subtitles_rejects_bad_content(client):
    with client.websocket_connect("/ws/subtitles") as ws:
        ws.send_json({"content": "no timings at all"})
        error = ws.receive_json()
        assert error["type"] == "error"


# --------------------------------------------------------------------------- #
# voice mode placeholder                                                       #
# --------------------------------------------------------------------------- #
def test_transcribe_returns_501_until_phase_5(client):
    resp = client.post("/api/transcribe")
    assert resp.status_code == 501
