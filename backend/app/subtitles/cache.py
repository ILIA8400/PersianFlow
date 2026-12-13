"""Thread-safe in-memory LRU translation cache.

Entries are isolated by a stable engine/config namespace as well as the
language pair and normalized text. This prevents a result produced by one
model or prompt from being reused by another.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict

from ..engines.base import normalize_text


def engine_cache_namespace(engine) -> str:
    """Return a stable cache scope for this engine and its output-affecting config.

    Transient state such as whether the model is currently loaded is excluded.
    Prompt templates are fingerprinted so changing v1/v2 or a custom prompt
    cannot silently reuse translations generated with the previous prompt.
    """
    identity = dict(engine.info())
    identity.pop("loaded", None)
    template = getattr(engine, "prompt_template", None)
    if isinstance(template, str):
        identity["prompt_template_sha256"] = hashlib.sha256(
            template.encode("utf-8")
        ).hexdigest()
    options = getattr(engine, "options", None)
    if isinstance(options, dict) and options:
        identity["options"] = options
    for attribute in ("max_decoding_length", "tokenizer_fallback_repo"):
        if hasattr(engine, attribute):
            identity[attribute] = getattr(engine, attribute)
    return json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str)


class TranslationCache:
    """LRU keyed by engine scope, source, target, and normalized text."""

    def __init__(self, max_entries: int = 8192) -> None:
        self.max_entries = max(1, int(max_entries))
        self._d: OrderedDict[str, str] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(text: str, src: str, tgt: str, namespace: str = "") -> str:
        h = hashlib.sha1()
        scope = f"{namespace}|" if namespace else ""
        h.update(f"{scope}{src}->{tgt}|{normalize_text(text)}".encode("utf-8"))
        return h.hexdigest()

    def get(self, text: str, src: str, tgt: str,
            namespace: str = "") -> str | None:
        key = self._key(text, src, tgt, namespace)
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        return None

    def put(self, text: str, src: str, tgt: str, translation: str,
            namespace: str = "") -> None:
        key = self._key(text, src, tgt, namespace)
        with self._lock:
            self._d[key] = translation
            self._d.move_to_end(key)
            while len(self._d) > self.max_entries:
                self._d.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._d)
