"""SRT / WebVTT parsing, writing and format detection.

Strict rule: timestamps are parsed into integer milliseconds and written
back with the same precision - no rounding, no re-timing, ever.
"""
from __future__ import annotations

import re

from .models import SubtitleCue


class SubtitleParseError(ValueError):
    """Raised when subtitle content cannot be understood."""


_SRT_TIME = re.compile(r"^(\d{1,3}):([0-5]\d):([0-5]\d)[,.](\d{1,3})$")
_VTT_TIME = re.compile(r"^(?:(\d{1,3}):)?([0-5]\d):([0-5]\d)\.(\d{1,3})$")


def _hmsm_to_ms(h: str, m: str, s: str, ms: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms.ljust(3, "0"))


def parse_timestamp(token: str, where: str = "cue") -> int:
    """Parse one timestamp token ('HH:MM:SS,mmm' or 'HH:MM:SS.mmm')."""
    token = token.strip()
    m = _SRT_TIME.match(token) or _VTT_TIME.match(token)
    if not m:
        raise SubtitleParseError(
            f"Bad timestamp {token!r} in {where}: expected "
            f"HH:MM:SS,mmm (SRT) or HH:MM:SS.mmm (VTT).")
    return _hmsm_to_ms(m.group(1) or "0", m.group(2), m.group(3),
                       m.group(4))


def _parse_timing_line(line: str, lineno: int) -> tuple[int, int]:
    left, sep, right = line.partition("-->")
    if not sep:
        raise SubtitleParseError(f"line {lineno}: missing '-->' separator.")
    right = right.split()[0] if right.split() else ""
    return (parse_timestamp(left, f"line {lineno}"),
            parse_timestamp(right, f"line {lineno}"))


def _split_lines(content: str) -> list[str]:
    if content.startswith("\ufeff"):
        content = content[1:]
    return content.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _scan_cues(lines: list[str]) -> list[SubtitleCue]:
    """Scan for 'start --> end' lines; text lines follow until a blank line."""
    cues: list[SubtitleCue] = []
    i, n = 0, len(lines)
    while i < n:
        if "-->" in lines[i]:
            start, end = _parse_timing_line(lines[i], i + 1)
            j = i + 1
            texts: list[str] = []
            while j < n and lines[j].strip() and "-->" not in lines[j]:
                texts.append(lines[j].strip())
                j += 1
            cues.append(SubtitleCue(len(cues) + 1, start, end,
                                    "\n".join(texts)))
            i = j
        else:
            i += 1
    return cues


def parse_srt(content: str) -> list[SubtitleCue]:
    cues = _scan_cues(_split_lines(content))
    if not cues:
        raise SubtitleParseError("No cue timings found in SRT data.")
    return cues


def parse_vtt(content: str) -> list[SubtitleCue]:
    lines = _split_lines(content)
    if not lines or not lines[0].strip().upper().startswith("WEBVTT"):
        raise SubtitleParseError(
            "VTT data must start with a 'WEBVTT' header line.")
    cues = _scan_cues(lines)
    if not cues:
        raise SubtitleParseError("No cue timings found in VTT data.")
    return cues


def detect_format(content: str) -> str:
    head = content.lstrip("\ufeff \t\r\n")[:32].upper()
    return "vtt" if head.startswith("WEBVTT") else "srt"


def parse(content: str, fmt: str = "auto") -> list[SubtitleCue]:
    fmt = (fmt or "auto").lower()
    if fmt in ("auto", ""):
        fmt = detect_format(content)
    if fmt == "srt":
        return parse_srt(content)
    if fmt == "vtt":
        return parse_vtt(content)
    raise SubtitleParseError(f"Unsupported subtitle format '{fmt}' "
                             "(use srt or vtt).")


def ms_to_srt_time(ms: int) -> str:
    h, r = divmod(int(ms), 3600000)
    m, r = divmod(r, 60000)
    s, r = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02},{r:03}"


def ms_to_vtt_time(ms: int) -> str:
    h, r = divmod(int(ms), 3600000)
    m, r = divmod(r, 60000)
    s, r = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02}.{r:03}"


def write_srt(cues: list[SubtitleCue]) -> str:
    blocks = []
    for i, c in enumerate(cues, 1):
        text = c.text.strip() or " "
        blocks.append(
            f"{i}\n{ms_to_srt_time(c.start_ms)} --> {ms_to_srt_time(c.end_ms)}\n{text}")
    return "\n\n".join(blocks) + "\n"


def write_vtt(cues: list[SubtitleCue]) -> str:
    blocks = ["WEBVTT"]
    for i, c in enumerate(cues, 1):
        text = c.text.strip() or " "
        blocks.append(
            f"\n{i}\n{ms_to_vtt_time(c.start_ms)} --> {ms_to_vtt_time(c.end_ms)}\n{text}")
    return "\n".join(blocks) + "\n"


def write(cues: list[SubtitleCue], fmt: str) -> str:
    if fmt == "srt":
        return write_srt(cues)
    if fmt == "vtt":
        return write_vtt(cues)
    raise SubtitleParseError(f"Unsupported subtitle format '{fmt}'.")
