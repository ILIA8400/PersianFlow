"""Tests for the command line interface (mocked engines)."""

from unittest import mock

import pytest
import requests

from app.cli import main


def test_missing_input(capsys):
    assert main([]) == 12
    assert "provide text" in capsys.readouterr().err


def test_text_and_file_conflict(tmp_path):
    corpus = tmp_path / "lines.txt"
    corpus.write_text("Hello\n", encoding="utf-8")
    assert main(["--file", str(corpus), "Hello"]) == 12


def test_unknown_engine_is_rejected_by_argparse():
    with pytest.raises(SystemExit):
        main(["--engine", "nope", "hi"])


def test_mock_translate_single(capsys):
    assert main(["--engine", "mock", "Hello world"]) == 0
    assert capsys.readouterr().out.strip() == "\u0633\u0644\u0627\u0645 \u062f\u0646\u06cc\u0627"


def test_mock_translate_unknown_text(capsys):
    assert main(["--engine", "mock", "A brand new sentence"]) == 0
    assert "[mock] A brand new sentence" in capsys.readouterr().out


def test_mock_context_flag(capsys):
    assert main(["--engine", "mock", "--context", "previous line", "Hello"]) == 0
    assert capsys.readouterr().out.strip() == "\u0633\u0644\u0627\u0645"


def test_mock_file_mode_preserves_blank_lines_and_order(tmp_path, capsys):
    corpus = tmp_path / "subs.txt"
    corpus.write_text("Hello\n\nThank you\n", encoding="utf-8")
    assert main(["--engine", "mock", "--file", str(corpus)]) == 0
    assert capsys.readouterr().out.splitlines() == ["\u0633\u0644\u0627\u0645", "", "\u0645\u0645\u0646\u0648\u0646"]


def test_mock_file_mode_stats(tmp_path, capsys):
    corpus = tmp_path / "subs.txt"
    corpus.write_text("Hello\nThank you\n", encoding="utf-8")
    code = main(["--engine", "mock", "--file", str(corpus), "--show-stats"])
    captured = capsys.readouterr()
    assert code == 0
    assert "STATS" in captured.err
    assert "engine=mock" in captured.err
    assert "segments=2" in captured.err
    assert "avg_latency_ms=" in captured.err


def test_empty_text_is_invalid_input(capsys):
    assert main(["--engine", "mock", "   "]) == 12
    assert "invalid input" in capsys.readouterr().err


def test_invalid_target_language(capsys):
    assert main(["--engine", "mock", "--target", "xx", "Hello"]) == 12
    assert "invalid input" in capsys.readouterr().err


def test_interactive_mode(monkeypatch, capsys):
    inputs = iter(["Hello", "Thank you", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    code = main(["--engine", "mock", "--interactive"])
    captured = capsys.readouterr()
    assert code == 0
    assert "\u0633\u0644\u0627\u0645" in captured.out
    assert "\u0645\u0645\u0646\u0648\u0646" in captured.out


def test_default_engine_unavailable_exit_code(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("app.core.config.DEFAULT_CONFIG_PATH",
                        tmp_path / "missing.json")
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.get",
        mock.Mock(side_effect=requests.ConnectionError("refused")),
    )
    code = main(["Hello"])
    assert code == 10
    assert "engine unavailable" in capsys.readouterr().err


def test_translation_failure_exit_code(monkeypatch, capsys):
    # load() must succeed before translate() can fail with HTTP 500
    ok_get = mock.Mock(status_code=200,
                       json=mock.Mock(return_value={"models": [
                           {"name": "translategemma:4b"}]}))
    monkeypatch.setattr("app.engines.ollama_engine.requests.get",
                        mock.Mock(return_value=ok_get))
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.post",
        mock.Mock(return_value=mock.Mock(status_code=500, text="boom",
                                         json=mock.Mock(return_value={}))),
    )
    code = main(["--engine", "ollama", "Hello"])
    assert code == 11
    assert "translation failed" in capsys.readouterr().err


def test_bad_config_file_exit_code(tmp_path, capsys):
    bad = tmp_path / "config.json"
    bad.write_text("{not json", encoding="utf-8")
    code = main(["--engine", "mock", "--config", str(bad), "Hello"])
    assert code == 12
    assert "configuration error" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# Phase 2: --subtitles mode                                                     #
# --------------------------------------------------------------------------- #
SRT_FIXTURE = (
    "1\n"
    "00:00:01,000 --> 00:00:03,000\n"
    "Hello world\n"
    "\n"
    "2\n"
    "00:00:04,000 --> 00:00:06,500\n"
    "Second line here\n"
)


def test_subtitles_mode_preserves_timestamps(tmp_path, capsys):
    srt = tmp_path / "input.srt"
    srt.write_text(SRT_FIXTURE, encoding="utf-8")
    assert main(["--engine", "mock", "--subtitles", str(srt)]) == 0
    out = capsys.readouterr().out
    assert "00:00:01,000 --> 00:00:03,000" in out
    assert "00:00:04,000 --> 00:00:06,500" in out
    # both cues carry translated text, on their original timing lines
    assert "Hello" in out
    assert "Second line here" in out


def test_subtitles_mode_single_cue_uses_phrase_book(tmp_path, capsys):
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello world\n",
                   encoding="utf-8")
    assert main(["--engine", "mock", "--subtitles", str(srt)]) == 0
    out = capsys.readouterr().out
    assert "\u0633\u0644\u0627\u0645 \u062f\u0646\u06cc\u0627" in out          # known mock phrase, translated in place


def test_subtitles_mode_stats(tmp_path, capsys):
    srt = tmp_path / "input.srt"
    srt.write_text(SRT_FIXTURE, encoding="utf-8")
    code = main(["--engine", "mock", "--subtitles", str(srt),
                 "--show-stats", "--workers", "2"])
    captured = capsys.readouterr()
    assert code == 0
    assert "cues=2" in captured.err
    assert "groups=1" in captured.err
    assert "workers=2" in captured.err


def test_subtitles_mode_rejects_unparseable_file(tmp_path, capsys):
    bad = tmp_path / "input.srt"
    bad.write_text("no timings at all", encoding="utf-8")
    assert main(["--engine", "mock", "--subtitles", str(bad)]) == 12
    assert "cannot parse" in capsys.readouterr().err


def test_subtitles_conflicts_with_text_and_file(tmp_path, capsys):
    corpus = tmp_path / "lines.txt"
    corpus.write_text("Hello\n", encoding="utf-8")
    assert main(["--engine", "mock", "--subtitles", str(corpus),
                 "--file", str(corpus)]) == 12
    assert main(["--engine", "mock", "--subtitles", str(corpus),
                 "Hello"]) == 12


def test_subtitles_mode_rejects_bad_workers(tmp_path, capsys):
    srt = tmp_path / "input.srt"
    srt.write_text(SRT_FIXTURE, encoding="utf-8")
    assert main(["--engine", "mock", "--subtitles", str(srt),
                 "--workers", "0"]) == 12
