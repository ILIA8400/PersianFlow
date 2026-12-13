"""Context-aware grouping of subtitle cues for translation requests.

Short consecutive cues are merged into one request (up to limits) so the
engine sees a fuller sentence and produces more natural Persian. A group
is flushed early when the last cue ends a sentence and the group already
carries enough text.
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import SubtitleCue

SENTENCE_ENDINGS = (".", "!", "?", "\u061f", "\u2026", ":")


def cue_text(cue: SubtitleCue) -> str:
    """Single-line, whitespace-normalized text of a cue."""
    return " ".join(cue.text.split())


@dataclass
class CueGroup:
    indices: list[int]      # positions into the original cue list
    text: str               # joined text sent to the engine


def build_groups(cues: list[SubtitleCue], max_chars: int = 420,
                 max_cues: int = 10,
                 sentence_flush_chars: int = 100) -> list[CueGroup]:
    groups: list[CueGroup] = []
    cur: list[int] = []
    parts: list[str] = []
    cur_len = 0

    def flush() -> None:
        nonlocal cur, parts, cur_len
        if cur:
            groups.append(CueGroup(cur, " ".join(parts)))
            cur, parts, cur_len = [], [], 0

    for i, cue in enumerate(cues):
        text = cue_text(cue)
        if not text:
            continue  # empty cues are never translated
        if cur and (cur_len + 1 + len(text) > max_chars
                    or len(cur) >= max_cues):
            flush()
        cur.append(i)
        parts.append(text)
        cur_len += len(text)
        if (cur_len >= sentence_flush_chars
                and text.endswith(SENTENCE_ENDINGS)):
            flush()
    flush()
    return groups
