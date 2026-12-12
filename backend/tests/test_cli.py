"""Tests for the Phase 1 command line interface (mocked engines)."""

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
    assert capsys.readouterr().out.strip() == "سلام دنیا"


def test_mock_translate_unknown_text(capsys):
    assert main(["--engine", "mock", "A brand new sentence"]) == 0
    assert "[mock] A brand new sentence" in capsys.readouterr().out


def test_mock_context_flag(capsys):
    assert main(["--engine", "mock", "--context", "previous line", "Hello"]) == 0
    assert capsys.readouterr().out.strip() == "سلام"


def test_mock_file_mode_preserves_blank_lines_and_order(tmp_path, capsys):
    corpus = tmp_path / "subs.txt"
    corpus.write_text("Hello\n\nThank you\n", encoding="utf-8")
    assert main(["--engine", "mock", "--file", str(corpus)]) == 0
    assert capsys.readouterr().out.splitlines() == ["سلام", "", "ممنون"]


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
    assert "سلام" in captured.out
    assert "ممنون" in captured.out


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
