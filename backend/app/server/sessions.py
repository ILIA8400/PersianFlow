"""Small in-memory session store for translated cue sets.

The extension uploads a translated subtitle file once and receives a
session id; the content script then fetches the cues by id. Sessions are
capped and expire (default 6h) so memory stays bounded.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict

from ..subtitles import SubtitleCue


class SessionStore:
    def __init__(self, max_sessions: int = 50,
                 ttl_s: int = 6 * 3600) -> None:
        self.max_sessions = max_sessions
        self.ttl_s = ttl_s
        self._d: "OrderedDict[str, tuple[list[SubtitleCue], float]]" = \
            OrderedDict()
        self._lock = threading.Lock()

    def add(self, cues: list[SubtitleCue]) -> str:
        self._prune()
        session_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._d[session_id] = (list(cues), time.time())
            while len(self._d) > self.max_sessions:
                self._d.popitem(last=False)
        return session_id

    def get(self, session_id: str) -> list[SubtitleCue] | None:
        with self._lock:
            item = self._d.get(session_id)
            if item is None:
                return None
            cues, created = item
            if time.time() - created > self.ttl_s:
                del self._d[session_id]
                return None
            return list(cues)

    def count(self) -> int:
        with self._lock:
            return len(self._d)

    def _prune(self) -> None:
        now = time.time()
        with self._lock:
            expired = [k for k, (_, t) in self._d.items()
                      if now - t > self.ttl_s]
            for k in expired:
                del self._d[k]
