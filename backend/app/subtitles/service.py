"""Subtitle translation pipeline.

group cues -> translate each group once (cache-aware) -> split translations
back over the original cues -> identical timestamps, natural text.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from ..engines.base import TranslationEngine, normalize_text
from .cache import TranslationCache, engine_cache_namespace
from .grouping import CueGroup, build_groups, cue_text
from .models import SubtitleCue
from .splitter import split_translation


class SubtitleTranslationService:
    """Translates parsed cues while preserving timestamps exactly."""

    def __init__(self, engine: TranslationEngine,
                 cache: TranslationCache | None = None) -> None:
        self.engine = engine
        self.cache = cache
        self.cache_namespace = engine_cache_namespace(engine)
        self.cache_hits = 0

    # ---------------------------------------------------------------- #
    # composable steps (the WebSocket route reuses them one by one)    #
    # ---------------------------------------------------------------- #
    def prepare(self, cues: list[SubtitleCue]
               ) -> tuple[list[CueGroup], list[str]]:
        groups = build_groups(cues)
        return groups, [g.text for g in groups]

    def translate_one(self, text: str, source_language: str,
                      target_language: str) -> str:
        """Translate one group text; cache-aware; empty text returns ''."""
        clean = normalize_text(text)
        if not clean:
            return ""
        cached = (self.cache.get(clean, source_language, target_language,
                                 self.cache_namespace)
                  if self.cache is not None else None)
        if cached is not None:
            self.cache_hits += 1
            return cached
        out = self.engine.translate(clean, source_language, target_language)
        if self.cache is not None:
            self.cache.put(clean, source_language, target_language, out,
                           self.cache_namespace)
        return out

    def batches(self, texts):
        size = getattr(self.engine, 'batch_size', 1)
        for i in range(0, len(texts), size):
            yield texts[i:i + size]

    def translate_groups(self, texts, src, tgt):
        if len(texts) == 1:
            return [self.translate_one(texts[0], src, tgt)]
        keys = [normalize_text(text) for text in texts]
        results = {'': ''}
        missing = []
        for key in dict.fromkeys(keys):
            if key:
                hit = (self.cache.get(key, src, tgt, self.cache_namespace)
                       if self.cache is not None else None)
                if hit is None:
                    missing.append(key)
                else:
                    results[key] = hit
        self.cache_hits += len(keys) - len(missing)
        if missing:
            for key, value in zip(missing, self.engine.translate_batch(missing, src, tgt)):
                results[key] = value
                if self.cache is not None:
                    self.cache.put(key, src, tgt, value, self.cache_namespace)
        return [results[key] for key in keys]

    def assemble(self, cues: list[SubtitleCue], groups: list[CueGroup],
                 translations: list[str]) -> list[SubtitleCue]:
        out = [SubtitleCue(c.index, c.start_ms, c.end_ms, c.text)
               for c in cues]
        for group, translated in zip(groups, translations):
            group_cues = [cues[i] for i in group.indices]
            parts = split_translation(group_cues, translated)
            for i, part in zip(group.indices, parts):
                out[i].text = part
        return out

    # ---------------------------------------------------------------- #
    # one-shot API                                                      #
    # ---------------------------------------------------------------- #
    def translate_cues(self, cues: list[SubtitleCue],
                       source_language: str = "en",
                       target_language: str = "fa",
                       workers: int = 1
                       ) -> tuple[list[SubtitleCue], dict]:
        """Translate all cues; returns (new cues, stats).

        Timestamps and indexes of the returned cues match the input.
        `workers > 1` translates independent groups in parallel (the
        results stay in the original order).
        """
        t0 = time.perf_counter()
        self.cache_hits = 0
        groups, texts = self.prepare(cues)

        if self.engine.name == 'api':
            translations = [value for batch in self.batches(texts)
                            for value in self.translate_groups(batch, source_language, target_language)]
        elif workers > 1 and len(texts) > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                translations = list(pool.map(
                    lambda t: self.translate_one(t, source_language,
                                                target_language), texts))
        else:
            translations = [self.translate_one(t, source_language,
                                               target_language)
                            for t in texts]

        out = self.assemble(cues, groups, translations)
        elapsed = time.perf_counter() - t0
        stats = {
            "cues": len(cues),
            "groups": len(groups),
            "requests": len(texts) - self.cache_hits,
            "cache_hits": self.cache_hits,
            "workers": workers,
            "elapsed_s": round(elapsed, 3),
        }
        return out, stats

    # ---------------------------------------------------------------- #
    # convenience: full file round-trip                                 #
    # ---------------------------------------------------------------- #
    def translate_file(self, content: str, fmt: str, source_language: str,
                       target_language: str, workers: int = 1
                       ) -> tuple[str, list[SubtitleCue], dict]:
        from .parsers import parse, write
        cues = parse(content, fmt)
        translated, stats = self.translate_cues(
            cues, source_language, target_language, workers=workers)
        return write(translated, fmt), translated, stats
