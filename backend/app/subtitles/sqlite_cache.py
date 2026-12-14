"""SQLite-backed persistent translation cache (Phase 6).

Each row is keyed by engine/config namespace, source, target, and normalized
text. The namespace prevents cross-engine collisions and fingerprints prompt
templates. WAL journaling keeps readers and the single writer from blocking
each other; each operation uses a short-lived connection.

``CacheStack`` composes the in-memory LRU with the SQLite layer:
* ``get``: memory hit first, else SQLite (and promote to memory),
* ``put``: both layers.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Optional

from ..engines.base import normalize_text
from .cache import TranslationCache

_SCHEMA = """
CREATE TABLE IF NOT EXISTS translations (
    key_hash   TEXT PRIMARY KEY,
    source     TEXT NOT NULL,
    target     TEXT NOT NULL,
    text       TEXT NOT NULL,
    translation TEXT NOT NULL,
    last_used  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_last_used ON translations (last_used);
"""


class SqliteTranslationCache:
    """Persistent translation cache: same key logic as TranslationCache."""

    def __init__(self, path: str | Path, max_entries: int = 65536) -> None:
        self.path = Path(path)
        self.max_entries = max(1, int(max_entries))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A dedicated lock serializes writes; readers rely on WAL + short
        # read transactions, so concurrent readers never block each other.
        self._write_lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
        self._clock = 0

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @staticmethod
    def _key(text: str, src: str, tgt: str, namespace: str = "") -> str:
        import hashlib
        h = hashlib.sha1()
        scope = f"{namespace}|" if namespace else ""
        h.update(f"{scope}{src}->{tgt}|{normalize_text(text)}".encode("utf-8"))
        return h.hexdigest()

    def get(self, text: str, src: str, tgt: str,
            namespace: str = "") -> Optional[str]:
        """Return the cached translation or None (miss)."""
        key = self._key(text, src, tgt, namespace)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT translation FROM translations WHERE key_hash = ?",
                (key,)).fetchone()
        if row is None:
            return None
        self._clock += 1
        try:
            with self._write_lock, self._connect() as conn:
                conn.execute(
                    "UPDATE translations SET last_used = ? WHERE key_hash = ?",
                    (self._clock, key))
        except sqlite3.Error:
            pass  # LRU bookkeeping is best-effort; reads never fail on it
        return row[0]

    def put(self, text: str, src: str, tgt: str, translation: str,
            namespace: str = "") -> None:
        key = self._key(text, src, tgt, namespace)
        normalized = normalize_text(text)
        if not normalized:
            return
        self._clock += 1
        with self._write_lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO translations "
                "(key_hash, source, target, text, translation, last_used) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (key, src, tgt, normalized, translation, self._clock))
            self._evict(conn)

    def _evict(self, conn: sqlite3.Connection) -> None:
        """Keep at most max_entries rows, dropping least-recently-used."""
        count = conn.execute(
            "SELECT COUNT(*) FROM translations").fetchone()[0]
        if count <= self.max_entries:
            return
        excess = count - self.max_entries
        conn.execute(
            "DELETE FROM translations WHERE key_hash IN ("
            "  SELECT key_hash FROM translations "
            "  ORDER BY last_used ASC LIMIT ?)", (excess,))

    def count(self) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM translations").fetchone()[0]

    def clear(self) -> None:
        with self._write_lock, self._connect() as conn:
            conn.execute("DELETE FROM translations")


class CacheStack:
    """Memory LRU in front of the SQLite store (same .get/.put surface)."""

    def __init__(self, memory: TranslationCache,
                 persistent: Optional[SqliteTranslationCache]) -> None:
        self.memory = memory
        self.persistent = persistent

    def get(self, text: str, src: str, tgt: str,
            namespace: str = "") -> Optional[str]:
        hit = self.memory.get(text, src, tgt, namespace)
        if hit is not None:
            return hit
        if self.persistent is None:
            return None
        stored = self.persistent.get(text, src, tgt, namespace)
        if stored is not None:
            # Promote: repeated hits will be answered from memory next time.
            self.memory.put(text, src, tgt, stored, namespace)
        return stored

    def put(self, text: str, src: str, tgt: str, translation: str,
            namespace: str = "") -> None:
        self.memory.put(text, src, tgt, translation, namespace)
        if self.persistent is not None:
            self.persistent.put(text, src, tgt, translation, namespace)

    def __len__(self) -> int:
        return len(self.memory)


def build_cache_stack(sqlite_path: Optional[str], max_entries: int,
                      memory_entries: int = 8192
                      ) -> tuple[TranslationCache, Optional[SqliteTranslationCache]]:
    """Build the (memory, persistent) pair the server/CLI should wire in."""
    memory = TranslationCache(max_entries=memory_entries)
    persistent = None
    if sqlite_path:
        persistent = SqliteTranslationCache(sqlite_path,
                                             max_entries=max_entries)
    return memory, persistent
