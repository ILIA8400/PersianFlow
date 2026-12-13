"""Phase 6 tests: SQLite persistent translation cache + CacheStack.

Covers the deferred-from-Phase-2 requirement: translations survive restarts.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import AppConfig, CacheSettings
from app.server.main import create_app
from app.subtitles import (CacheStack, SqliteTranslationCache,
                           TranslationCache)


@pytest.fixture()
def cache_path(tmp_path):
    return tmp_path / "tcache.sqlite"


def test_put_get_round_trip(cache_path):
    c = SqliteTranslationCache(cache_path)
    c.put("Hello world", "en", "fa", "سلام دنیا")
    assert c.get("Hello world", "en", "fa") == "سلام دنیا"


def test_get_miss_returns_none(cache_path):
    c = SqliteTranslationCache(cache_path)
    assert c.get("nope", "en", "fa") is None


def test_key_normalizes_whitespace(cache_path):
    c = SqliteTranslationCache(cache_path)
    c.put("  Hello   world ", "en", "fa", "سلام دنیا")
    assert c.get("Hello world", "en", "fa") == "سلام دنیا"


def test_keys_include_language_pair(cache_path):
    c = SqliteTranslationCache(cache_path)
    c.put("Hello", "en", "fa", "سلام")
    assert c.get("Hello", "en", "de") is None


def test_cache_namespace_isolates_engine_results(cache_path):
    c = SqliteTranslationCache(cache_path)
    c.put("same sentence", "en", "fa", "translation from Ollama",
          namespace="ollama")
    assert c.get("same sentence", "en", "fa", namespace="nllb") is None
    assert c.get("same sentence", "en", "fa",
                 namespace="ollama") == "translation from Ollama"


def test_lru_eviction_respects_max_entries(cache_path):
    c = SqliteTranslationCache(cache_path, max_entries=3)
    for i in range(5):
        c.put(f"line {i}", "en", "fa", f"fa {i}")
    assert c.count() == 3
    # the two oldest entries were evicted, the newest survive
    assert c.get("line 0", "en", "fa") is None
    assert c.get("line 4", "en", "fa") == "fa 4"


def test_persistence_across_restart(cache_path):
    """Acceptance: cache survives process restarts."""
    first = SqliteTranslationCache(cache_path)
    first.put("Hello world", "en", "fa", "سلام دنیا")
    del first
    reopened = SqliteTranslationCache(cache_path)
    assert reopened.count() == 1
    assert reopened.get("Hello world", "en", "fa") == "سلام دنیا"


def test_clear(cache_path):
    c = SqliteTranslationCache(cache_path)
    c.put("a", "en", "fa", "۱")
    c.clear()
    assert c.count() == 0


# --------------------------------------------------------------------------- #
# CacheStack: memory + persistent composite                                    #
# --------------------------------------------------------------------------- #
def _stack(tmp_path):
    memory = TranslationCache(max_entries=8)
    persistent = SqliteTranslationCache(tmp_path / "stack.sqlite")
    return CacheStack(memory, persistent)


def test_stack_miss_falls_through_to_sqlite(tmp_path):
    stack = _stack(tmp_path)
    stack.persistent.put("Hello", "en", "fa", "سلام")
    assert stack.memory.get("Hello", "en", "fa") is None
    assert stack.get("Hello", "en", "fa") == "سلام"
    # promoted to memory for the next lookup
    assert stack.memory.get("Hello", "en", "fa") == "سلام"


def test_stack_put_writes_both_layers(tmp_path):
    stack = _stack(tmp_path)
    stack.put("Hello", "en", "fa", "سلام")
    assert stack.memory.get("Hello", "en", "fa") == "سلام"
    assert stack.persistent.get("Hello", "en", "fa") == "سلام"


def test_stack_memory_hit_skips_sqlite(tmp_path):
    stack = _stack(tmp_path)
    stack.put("Hello", "en", "fa", "سلام")
    stack.persistent.clear()          # memory alone must answer now
    assert stack.get("Hello", "en", "fa") == "سلام"


def test_stack_without_persistent_behaves_like_memory():
    stack = CacheStack(TranslationCache(), None)
    stack.put("Hello", "en", "fa", "سلام")
    assert stack.get("Hello", "en", "fa") == "سلام"
    assert stack.persistent is None


# --------------------------------------------------------------------------- #
# server integration: translations persist across app restarts                #
# --------------------------------------------------------------------------- #
def test_server_translations_survive_restart(tmp_path):
    sqlite_path = str(tmp_path / "server.sqlite")
    cfg = AppConfig(default_engine="mock",
                    cache=CacheSettings(enabled=True,
                                        sqlite_path=sqlite_path))
    with TestClient(create_app(cfg)) as c1:
        r1 = c1.post("/api/translate", json={"text": "Hello world"}).json()
        assert r1["cached"] is False

    # a brand-new app instance (simulated restart) must hit the disk cache
    with TestClient(create_app(cfg)) as c2:
        r2 = c2.post("/api/translate", json={"text": "Hello world"}).json()
        assert r2["cached"] is True
        assert r2["translation"] == r1["translation"]


def test_server_cache_isolated_when_switching_engines(tmp_path, monkeypatch):
    """The same input must be translated by the selected engine, not another engine's cache."""
    from app.engines.mock_engine import MockTranslationEngine

    def fake_create_engine(name, config, **kwargs):
        engine = MockTranslationEngine(prefix=f"[{name}] ")
        engine.name = name
        return engine

    monkeypatch.setattr("app.server.registry.create_engine", fake_create_engine)
    cfg = AppConfig(
        default_engine="mock",
        cache=CacheSettings(enabled=True,
                            sqlite_path=str(tmp_path / "engine-cache.sqlite")),
    )
    with TestClient(create_app(cfg)) as client:
        first = client.post("/api/translate",
                            json={"text": "A sentence not in the phrase book."})
        second = client.post("/api/translate",
                             json={"text": "A sentence not in the phrase book.",
                                   "engine": "nllb"})
        repeated = client.post("/api/translate",
                               json={"text": "A sentence not in the phrase book.",
                                     "engine": "nllb"})

    assert first.status_code == second.status_code == repeated.status_code == 200
    assert first.json()["translation"] != second.json()["translation"]
    assert second.json()["cached"] is False
    assert repeated.json()["cached"] is True


def test_server_default_stays_in_memory_when_disabled(tmp_path):
    cfg = AppConfig(default_engine="mock",
                    cache=CacheSettings(enabled=False))
    with TestClient(create_app(cfg)) as c:
        r1 = c.post("/api/translate", json={"text": "Hello world"}).json()
        assert r1["cached"] is False
    # no sqlite file was created anywhere near the project root
    assert not (tmp_path / "translation-cache.sqlite").exists()
