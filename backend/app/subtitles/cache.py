"""Thread-safe in-memory LRU translation cache.

Shared across requests via app.state (Phase 3+). Duplicate subtitle lines
("OK." / "Subscribe!" ...) are translated only once per file.
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

from ..engines.base import normalize_text


class TranslationCache:
    """LRU keyed by (source, target, normalized text)."""

    def __init__(self, max_entries: int = 8192) -> None:
        self.max_entries = max(1, int(max_entries))
        self._d: OrderedDict[str, str] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(text: str, src: str, tgt: str) -> str:
        h = hashlib.sha1()
        h.update(f"{src}->{tgt}|{normalize_text(text)}".encode("utf-8"))
        return h.hexdigest()

    def get(self, text: str, src: str, tgt: str) -> str | None:
        key = self._key(text, src, tgt)
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        return None

    def put(self, text: str, src: str, tgt: str, translation: str) -> None:
        key = self._key(text, src, tgt)
        with self._lock:
            self._d[key] = translation
            self._d.move_to_end(key)
            while len(self._d) > self.max_entries:
                self._d.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._d)
