"""Boundary repair: split one group translation back across its cues.

The Persian text of a translated group is distributed over the original
cues proportionally to their English text length, at word boundaries, so
every original timestamp gets a sensible share and no words are lost.
"""
from __future__ import annotations

from ..engines.base import normalize_text
from .grouping import cue_text
from .models import SubtitleCue


def split_translation(cues: list[SubtitleCue], translated: str) -> list[str]:
    """Return exactly len(cues) strings that re-join to the translation."""
    translated = normalize_text(translated)
    if len(cues) <= 1:
        return [translated]
    words = translated.split()
    if not words:
        return ["" for _ in cues]

    weights = [max(len(cue_text(c)), 1) for c in cues]
    total = sum(weights)

    targets: list[int] = []
    acc = 0.0
    for w in weights:
        acc += w / total
        targets.append(round(acc * len(words)))
    targets[-1] = len(words)

    if len(words) >= len(cues):
        # Force strictly increasing targets: at least one word per cue.
        for i in range(1, len(targets)):
            if targets[i] <= targets[i - 1]:
                targets[i] = targets[i - 1] + 1
        if targets[-1] > len(words):
            # Too aggressive after fixing: re-clamp from the end.
            targets[-1] = len(words)
            for i in range(len(targets) - 2, -1, -1):
                if targets[i] >= targets[i + 1]:
                    targets[i] = targets[i + 1] - 1
                if targets[i] < 0:
                    targets[i] = 0

    parts: list[str] = []
    prev = 0
    for t in targets:
        parts.append(" ".join(words[prev:t]))
        prev = t
    return parts
