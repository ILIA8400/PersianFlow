"""Core subtitle data model shared by parsers, services and the server."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SubtitleCue:
    """One subtitle entry.

    Timestamps are integer milliseconds and are NEVER modified by the
    translation pipeline (spec: strict timestamp preservation).
    """

    index: int
    start_ms: int
    end_ms: int
    text: str = ""

    def duration_ms(self) -> int:
        return max(self.end_ms - self.start_ms, 0)

    def as_dict(self) -> dict:
        return {"index": self.index, "start_ms": self.start_ms,
                "end_ms": self.end_ms, "text": self.text}

    @staticmethod
    def from_dict(d: dict) -> "SubtitleCue":
        return SubtitleCue(int(d["index"]), int(d["start_ms"]),
                           int(d["end_ms"]), str(d.get("text", "")))
