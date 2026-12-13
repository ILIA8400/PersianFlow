"""Phase 2 tests: SRT/VTT parsing, grouping, splitting, service pipeline.

All offline (mock engine); no models, no network.
"""
from __future__ import annotations

import pytest

from app.engines.mock_engine import MockTranslationEngine
from app.subtitles import (SubtitleCue, SubtitleParseError,
                           SubtitleTranslationService, TranslationCache,
                           build_groups, parse, parse_srt, parse_timestamp,
                           parse_vtt, split_translation, write)

SRT_SAMPLE = (
    "1\n"
    "00:00:01,000 --> 00:00:03,000\n"
    "Hello world\n"
    "\n"
    "2\n"
    "00:00:04,000 --> 00:00:06,500\n"
    "Second line here\n"
)

VTT_SAMPLE = (
    "WEBVTT\n"
    "\n"
    "NOTE this is a comment\n"
    "\n"
    "1\n"
    "00:00:01.000 --> 00:00:03.000 align:start\n"
    "Hello\n"
    "\n"
    "00:00:05.000 --> 00:00:07.500\n"
    "Second cue\n"
)


# --------------------------------------------------------------------------- #
# parsers                                                                      #
# --------------------------------------------------------------------------- #
def test_parse_srt_timestamps_and_text():
    cues = parse_srt(SRT_SAMPLE)
    assert len(cues) == 2
    assert (cues[0].start_ms, cues[0].end_ms) == (1000, 3000)
    assert cues[0].text == "Hello world"
    assert (cues[1].start_ms, cues[1].end_ms) == (4000, 6500)


def test_parse_vtt_with_note_and_settings():
    cues = parse_vtt(VTT_SAMPLE)
    assert len(cues) == 2
    assert (cues[0].start_ms, cues[0].end_ms) == (1000, 3000)
    assert cues[0].text == "Hello"
    assert (cues[1].start_ms, cues[1].end_ms) == (5000, 7500)


def test_parse_auto_detect():
    assert parse(SRT_SAMPLE, "auto")[0].start_ms == 1000
    assert parse(VTT_SAMPLE, "auto")[0].start_ms == 1000


def test_srt_write_roundtrip_preserves_times():
    cues = parse_srt(SRT_SAMPLE)
    text = write(cues, "srt")
    assert "00:00:04,000 --> 00:00:06,500" in text
    again = parse_srt(text)
    assert [(c.start_ms, c.end_ms) for c in again] == \
        [(c.start_ms, c.end_ms) for c in cues]


def test_vtt_write_roundtrip_preserves_times():
    cues = parse_vtt(VTT_SAMPLE)
    again = parse_vtt(write(cues, "vtt"))
    assert [(c.start_ms, c.end_ms) for c in again] == \
        [(c.start_ms, c.end_ms) for c in cues]


def test_bad_timestamp_raises():
    with pytest.raises(SubtitleParseError):
        parse_timestamp("00:00:1,000")
    with pytest.raises(SubtitleParseError):
        parse_srt("1\n00:00:1,000 --> 00:00:03,000\nbroken\n")
    with pytest.raises(SubtitleParseError):
        parse_srt("no timings at all")
    with pytest.raises(SubtitleParseError):
        parse_vtt("1\n00:00:01.000 --> 00:00:03.000\nx\n")  # missing WEBVTT


def test_crlf_and_bom_are_tolerated():
    raw = "\ufeff1\r\n00:00:01,000 --> 00:00:02,000\r\nHi\r\n"
    cues = parse_srt(raw)
    assert cues[0].text == "Hi" and cues[0].start_ms == 1000


# --------------------------------------------------------------------------- #
# grouping                                                                     #
# --------------------------------------------------------------------------- #
def _cues(*texts):
    return [SubtitleCue(i + 1, i * 1000, i * 1000 + 900, t)
            for i, t in enumerate(texts)]


def test_grouping_splits_on_max_chars():
    cues = _cues("Hi.", "This is a longer sentence.", "Another one here.")
    groups = build_groups(cues, max_chars=20, sentence_flush_chars=999)
    assert [g.indices for g in groups] == [[0], [1], [2]]


def test_grouping_merges_short_cues():
    cues = _cues("Hi.", "How are you?", "Fine.")
    groups = build_groups(cues, max_chars=100, sentence_flush_chars=999)
    assert len(groups) == 1
    assert groups[0].text == "Hi. How are you? Fine."
    assert groups[0].indices == [0, 1, 2]


def test_grouping_flushes_on_sentence_boundary():
    long_a = "A" * 99 + "."        # 100 chars, sentence end
    long_b = "B" * 80
    cues = _cues(long_a, long_b)
    groups = build_groups(cues, max_chars=1000, sentence_flush_chars=100)
    assert [g.indices for g in groups] == [[0], [1]]


def test_empty_text_cues_are_skipped_in_grouping():
    cues = _cues("", "Real text.")
    groups = build_groups(cues)
    assert groups[0].indices == [1]


# --------------------------------------------------------------------------- #
# splitter (boundary repair)                                                   #
# --------------------------------------------------------------------------- #
def test_split_single_cue_passthrough():
    parts = split_translation(_cues("one two"), "سلام دنیا")
    assert parts == ["سلام دنیا"]


def test_split_proportional_no_words_lost():
    cues = _cues("aa", "bbbb")     # weights 2 and 4
    parts = split_translation(cues, "یک دو سه چهار پنج شش")
    assert len(parts) == 2
    assert parts[0] and parts[1]
    assert " ".join(parts) == "یک دو سه چهار پنج شش"
    # weight 2/6 -> 2 of 6 words; weight 4/6 -> 4 of 6 words
    assert len(parts[0].split()) == 2
    assert len(parts[1].split()) == 4


def test_split_guarantees_one_word_per_cue():
    cues = _cues("a", "b", "c")
    parts = split_translation(cues, "یک دو سه")
    assert parts == ["یک", "دو", "سه"]


def test_split_empty_translation():
    cues = _cues("a", "b")
    assert split_translation(cues, "") == ["", ""]


# --------------------------------------------------------------------------- #
# service pipeline                                                             #
# --------------------------------------------------------------------------- #
def test_service_preserves_timestamps_exactly():
    cues = parse_srt(SRT_SAMPLE)
    # prefix="" -> the mock echoes its input verbatim, so the split is
    # fully deterministic for the assertions below.
    service = SubtitleTranslationService(MockTranslationEngine(prefix=""))
    out, stats = service.translate_cues(cues, "en", "fa")
    assert [(c.start_ms, c.end_ms) for c in out] == \
        [(1000, 3000), (4000, 6500)]
    assert [c.index for c in out] == [1, 2]
    assert stats["cues"] == 2
    assert all(c.text for c in out)
    assert out[0].text == "Hello world"
    assert out[1].text == "Second line here"


def test_service_single_request_for_duplicate_cues_in_one_group():
    cues = _cues("Same.", "Same.")
    service = SubtitleTranslationService(MockTranslationEngine(prefix=""))
    out, stats = service.translate_cues(cues, "en", "fa")
    # both cues joined into ONE group -> exactly one engine request
    assert stats["requests"] == 1
    assert stats["groups"] == 1
    assert all(c.text for c in out)


def test_translate_one_uses_cache():
    cache = TranslationCache()
    service = SubtitleTranslationService(MockTranslationEngine(prefix=""),
                                         cache=cache)
    a = service.translate_one("Same text.", "en", "fa")
    assert service.cache_hits == 0
    b = service.translate_one("Same text.", "en", "fa")
    assert service.cache_hits == 1
    assert a == b
    other = service.translate_one("Different text!", "en", "fa")
    assert service.cache_hits == 1      # only the identical text was cached
    assert other != a


def test_service_cache_isolated_by_engine():
    cache = TranslationCache()
    first_engine = MockTranslationEngine(prefix="[first] ")
    second_engine = MockTranslationEngine(prefix="[second] ")
    second_engine.name = "second"

    first = SubtitleTranslationService(first_engine, cache=cache)
    second = SubtitleTranslationService(second_engine, cache=cache)

    first_result = first.translate_one("A sentence not in the phrase book.", "en", "fa")
    second_result = second.translate_one("A sentence not in the phrase book.", "en", "fa")

    assert first_result != second_result
    assert second.cache_hits == 0


def test_cache_lru_eviction():
    cache = TranslationCache(max_entries=2)
    cache.put("a", "en", "fa", "۱")
    cache.put("b", "en", "fa", "۲")
    cache.get("a", "en", "fa")          # refresh "a"
    cache.put("c", "en", "fa", "۳")     # evicts "b" (least recent)
    assert cache.get("a", "en", "fa") == "۱"
    assert cache.get("b", "en", "fa") is None
    assert cache.get("c", "en", "fa") == "۳"


def test_service_translate_file_roundtrip():
    service = SubtitleTranslationService(MockTranslationEngine())
    content, cues, stats = service.translate_file(SRT_SAMPLE, "srt", "en",
                                                 "fa")
    assert "00:00:01,000 --> 00:00:03,000" in content
    assert len(cues) == 2
    assert stats["groups"] >= 1


def test_service_parallel_workers_preserve_order():
    cues = _cues(*[f"Line number {i} here." for i in range(8)])
    service = SubtitleTranslationService(MockTranslationEngine(prefix=""))
    out, stats = service.translate_cues(cues, "en", "fa", workers=4)
    assert stats["workers"] == 4
    assert len(out) == 8
    for i, cue in enumerate(out):
        assert f"Line number {i} here." in cue.text
