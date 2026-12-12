"""Tests for translation engines. All AI backends are mocked or faked."""

import sys
import types
from pathlib import Path
from unittest import mock

import pytest
import requests

from app.core.errors import EngineNotAvailableError, TranslationFailedError
from app.engines.base import TranslationEngine, validate_segment
from app.engines.ct2_nllb_engine import CTranslate2NllbEngine
from app.engines.mock_engine import MockTranslationEngine
from app.engines.ollama_engine import OllamaTranslationEngine, _clean_output


# ---------------------------------------------------------------------------
# Base interface
# ---------------------------------------------------------------------------

class _RecordingEngine(TranslationEngine):
    name = "recording"
    model = "test-model"

    def __init__(self):
        self.loaded_count = 0
        self._loaded = False
        self.translated = []

    def load(self):
        self.loaded_count += 1
        self._loaded = True

    def unload(self):
        self._loaded = False

    def is_loaded(self):
        return self._loaded

    def translate(self, text, source_language="en", target_language="fa",
                  context=None):
        self.ensure_loaded()
        self.translated.append((text, context))
        return text.upper()


def test_ensure_loaded_lazy_and_idempotent():
    engine = _RecordingEngine()
    engine.ensure_loaded()
    engine.ensure_loaded()
    assert engine.loaded_count == 1
    assert engine.is_loaded()


def test_default_translate_batch_preserves_order_and_context():
    engine = _RecordingEngine()
    result = engine.translate_batch(["a", "b", "c"],
                                    contexts=["ctx-a", None, "ctx-c"])
    assert result == ["A", "B", "C"]
    assert engine.translated == [("a", "ctx-a"), ("b", None), ("c", "ctx-c")]


def test_default_translate_batch_context_length_mismatch():
    engine = _RecordingEngine()
    with pytest.raises(ValueError, match="contexts length"):
        engine.translate_batch(["a"], contexts=[None, None])


def test_info_reports_engine_and_model():
    engine = _RecordingEngine()
    assert engine.info() == {"engine": "recording", "model": "test-model",
                             "loaded": False}


def test_validate_segment_rejects_bad_input():
    with pytest.raises(ValueError, match="must be a string"):
        validate_segment(None)
    with pytest.raises(ValueError, match="empty"):
        validate_segment("")
    with pytest.raises(ValueError, match="empty"):
        validate_segment("   ")
    with pytest.raises(ValueError, match="characters"):
        validate_segment("x" * 11, max_chars=10)


def test_validate_segment_accepts_normal_text():
    validate_segment("Hello", max_chars=100)


# ---------------------------------------------------------------------------
# Mock engine
# ---------------------------------------------------------------------------

def test_mock_known_phrases():
    engine = MockTranslationEngine()
    engine.load()
    assert engine.translate("Hello") == "سلام"
    assert engine.translate("Hello world") == "سلام دنیا"
    assert engine.translate("How are you?") == "حالت چطوره؟"


def test_mock_unknown_text_gets_prefix():
    engine = MockTranslationEngine()
    engine.load()
    assert engine.translate("Some random sentence") == "[mock] Some random sentence"


def test_mock_lazy_loading_and_unload():
    engine = MockTranslationEngine()
    assert not engine.is_loaded()
    assert engine.translate("Hello") == "سلام"  # auto-loads
    assert engine.is_loaded()
    engine.unload()
    assert not engine.is_loaded()


def test_mock_records_calls():
    engine = MockTranslationEngine()
    engine.translate("Hello", context="hi")
    assert engine.calls == [{
        "text": "Hello", "source_language": "en",
        "target_language": "fa", "context": "hi",
    }]


def test_mock_custom_mapping():
    engine = MockTranslationEngine(mapping={"Bye": "خداحافظ"})
    engine.load()
    assert engine.translate("Bye") == "خداحافظ"


def test_mock_rejects_empty_input():
    engine = MockTranslationEngine()
    engine.load()
    with pytest.raises(ValueError):
        engine.translate("  ")


# ---------------------------------------------------------------------------
# Ollama engine (HTTP mocked)
# ---------------------------------------------------------------------------

def _ollama_engine(**kwargs):
    defaults = dict(model="translategemma:4b")
    defaults.update(kwargs)
    return OllamaTranslationEngine(**defaults)


def _get_response(payload, status=200):
    response = mock.Mock(status_code=status)
    response.json.return_value = payload
    response.text = "error body"
    return response


def test_ollama_load_ok(monkeypatch):
    response = _get_response({"models": [{"name": "translategemma:4b"}]})
    monkeypatch.setattr("app.engines.ollama_engine.requests.get",
                        mock.Mock(return_value=response))
    engine = _ollama_engine()
    engine.load()
    assert engine.is_loaded()


def test_ollama_load_accepts_tag_variants(monkeypatch):
    # requesting translategemma:4b while another translategemma tag is installed
    response = _get_response({"models": [{"name": "translategemma:4b-it-bf16"}]})
    monkeypatch.setattr("app.engines.ollama_engine.requests.get",
                        mock.Mock(return_value=response))
    engine = _ollama_engine()
    engine.load()
    assert engine.is_loaded()


def test_ollama_load_server_unreachable(monkeypatch):
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.get",
        mock.Mock(side_effect=requests.ConnectionError("refused")),
    )
    engine = _ollama_engine()
    with pytest.raises(EngineNotAvailableError, match="cannot reach Ollama"):
        engine.load()


def test_ollama_load_model_missing(monkeypatch):
    response = _get_response({"models": [{"name": "llama3:8b"}]})
    monkeypatch.setattr("app.engines.ollama_engine.requests.get",
                        mock.Mock(return_value=response))
    engine = _ollama_engine()
    with pytest.raises(EngineNotAvailableError,
                       match=r"ollama pull translategemma:4b"):
        engine.load()


def test_ollama_load_bad_http_status(monkeypatch):
    response = _get_response({}, status=500)
    monkeypatch.setattr("app.engines.ollama_engine.requests.get",
                        mock.Mock(return_value=response))
    engine = _ollama_engine()
    with pytest.raises(EngineNotAvailableError, match="HTTP 500"):
        engine.load()


def test_ollama_load_invalid_json(monkeypatch):
    response = mock.Mock(status_code=200)
    response.json.side_effect = ValueError("not json")
    monkeypatch.setattr("app.engines.ollama_engine.requests.get",
                        mock.Mock(return_value=response))
    engine = _ollama_engine()
    with pytest.raises(EngineNotAvailableError, match="invalid JSON"):
        engine.load()


def test_ollama_translate_builds_official_prompt(monkeypatch):
    post = mock.Mock(return_value=_get_response({"response": "سلام دنیا"}))
    monkeypatch.setattr("app.engines.ollama_engine.requests.post", post)
    engine = _ollama_engine()
    engine._loaded = True
    assert engine.translate("Hello world") == "سلام دنیا"
    payload = post.call_args.kwargs["json"]
    assert payload["model"] == "translategemma:4b"
    assert payload["stream"] is False
    assert payload["options"] == {"temperature": 0.0}
    prompt = payload["prompt"]
    assert prompt.startswith(
        "You are a professional English (en) to Persian (fa) translator."
    )
    # Official TranslateGemma prompt guide: two blank lines before the text.
    assert "into Persian:\n\n\nHello world" in prompt
    assert prompt.endswith("Hello world")


def test_ollama_translate_http_404(monkeypatch):
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.post",
        mock.Mock(return_value=_get_response({}, status=404)),
    )
    engine = _ollama_engine()
    with pytest.raises(EngineNotAvailableError, match="ollama pull"):
        engine.translate("Hello")


def test_ollama_translate_http_500(monkeypatch):
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.post",
        mock.Mock(return_value=_get_response({}, status=500)),
    )
    engine = _ollama_engine()
    with pytest.raises(TranslationFailedError, match="HTTP 500"):
        engine.translate("Hello")


def test_ollama_translate_empty_response(monkeypatch):
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.post",
        mock.Mock(return_value=_get_response({"response": "   "})),
    )
    engine = _ollama_engine()
    with pytest.raises(TranslationFailedError, match="empty translation"):
        engine.translate("Hello")


def test_ollama_translate_connection_error(monkeypatch):
    monkeypatch.setattr(
        "app.engines.ollama_engine.requests.post",
        mock.Mock(side_effect=requests.Timeout("timed out")),
    )
    engine = _ollama_engine()
    with pytest.raises(EngineNotAvailableError, match="Ollama request failed"):
        engine.translate("Hello")


def test_ollama_num_threads_option():
    engine = _ollama_engine(num_threads=4)
    assert engine.options["num_thread"] == 4


def test_ollama_temperature_disabled():
    engine = _ollama_engine(temperature=None)
    assert "temperature" not in engine.options


def test_ollama_rejects_oversized_input():
    engine = _ollama_engine(max_input_chars=10)
    with pytest.raises(ValueError, match="characters"):
        engine.translate("x" * 11)


def test_clean_output_variants():
    assert _clean_output("  سلام  ") == "سلام"
    assert _clean_output("```سلام```") == "سلام"
    assert _clean_output('"سلام"') == "سلام"
    assert _clean_output("'سلام'") == "سلام"


# ---------------------------------------------------------------------------
# NLLB / CTranslate2 engine (modules faked)
# ---------------------------------------------------------------------------

class _FakeResult:
    def __init__(self, hypotheses):
        self.hypotheses = hypotheses


class _FakeTranslator:
    last_instance = None

    def __init__(self, model_path, device="cpu", compute_type="int8",
                 inter_threads=1, intra_threads=None):
        self.model_path = model_path
        self.device = device
        self.compute_type = compute_type
        self.intra_threads = intra_threads
        self.calls = []
        _FakeTranslator.last_instance = self

    def translate_batch(self, token_batch, target_prefix=None, beam_size=4,
                        max_decoding_length=256):
        self.calls.append({
            "tokens": [list(tokens) for tokens in token_batch],
            "target_prefix": target_prefix,
            "beam_size": beam_size,
        })
        results = []
        for index, tokens in enumerate(token_batch):
            prefix = target_prefix[index] if target_prefix else []
            results.append(_FakeResult([prefix + list(tokens)]))
        return results


class _FakeTokenizer:
    """Minimal stand-in for an NLLB tokenizer (tokens are plain words)."""

    eos_token = "</s>"

    def encode(self, text, add_special_tokens=True):
        return text.split()

    def convert_ids_to_tokens(self, ids):
        return list(ids)

    def convert_tokens_to_ids(self, tokens):
        return list(tokens)

    def decode(self, ids, skip_special_tokens=True):
        special = {"</s>", "<unk>", "eng_Latn", "pes_Arab"}
        return " ".join(t for t in ids if t not in special)


class _FakeAutoTokenizer:
    @staticmethod
    def from_pretrained(name):
        return _FakeTokenizer()


def _install_fakes(monkeypatch, tmp_path):
    ct2 = types.ModuleType("ctranslate2")
    ct2.Translator = _FakeTranslator
    transformers_mod = types.ModuleType("transformers")
    transformers_mod.AutoTokenizer = _FakeAutoTokenizer
    monkeypatch.setitem(sys.modules, "ctranslate2", ct2)
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)
    model_dir = tmp_path / "nllb-int8"
    model_dir.mkdir()
    (model_dir / "model.bin").write_bytes(b"x")
    return model_dir


def test_nllb_missing_model_dir(monkeypatch, tmp_path):
    _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=tmp_path / "missing")
    with pytest.raises(EngineNotAvailableError, match="not found"):
        engine.load()


def test_nllb_missing_dependency(monkeypatch, tmp_path):
    model_dir = tmp_path / "m"
    model_dir.mkdir()
    (model_dir / "model.bin").write_bytes(b"x")
    # None in sys.modules makes `import ctranslate2` raise ImportError
    monkeypatch.setitem(sys.modules, "ctranslate2", None)
    monkeypatch.setitem(sys.modules, "transformers", None)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    with pytest.raises(EngineNotAvailableError, match="not installed"):
        engine.load()


def test_nllb_load_and_translate_roundtrip(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    assert not engine.is_loaded()
    engine.load()
    assert engine.is_loaded()
    # the fake translator echoes tokens back, with the language prefix dropped
    assert engine.translate("Hello world") == "Hello world"
    translator = _FakeTranslator.last_instance
    assert translator.compute_type == "int8"
    assert translator.device == "cpu"


def test_nllb_uses_flores_codes_and_beam_size(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir, beam_size=3)
    engine.load()
    engine.translate("Hi")
    call = _FakeTranslator.last_instance.calls[0]
    # NLLB source format: [eng_Latn] <source tokens> [</s>]
    assert call["tokens"] == [["eng_Latn", "Hi", "</s>"]]
    assert call["target_prefix"] == [["pes_Arab"]]  # FLORES-200 Persian code
    assert call["beam_size"] == 3


def test_nllb_batch_chunking_preserves_order(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir, max_batch_size=2)
    engine.load()
    results = engine.translate_batch(["one", "two", "three", "four", "five"])
    assert results == ["one", "two", "three", "four", "five"]
    sizes = [len(call["tokens"]) for call in _FakeTranslator.last_instance.calls]
    assert sizes == [2, 2, 1]


def test_nllb_context_accepted_but_ignored(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    engine.load()
    assert engine.translate_batch(["a"], contexts=["whatever"]) == ["a"]


def test_nllb_empty_batch_returns_empty_list(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    engine.load()
    assert engine.translate_batch([]) == []


def test_nllb_batch_rejects_empty_segment(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    engine.load()
    with pytest.raises(ValueError, match="empty"):
        engine.translate_batch(["ok", "  "])


def test_nllb_unsupported_language(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    engine.load()
    with pytest.raises(ValueError, match="unsupported language 'xx'"):
        engine.translate("Hello", target_language="xx")


def test_nllb_empty_hypothesis(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)

    class _EmptyTranslator(_FakeTranslator):
        def translate_batch(self, token_batch, target_prefix=None, beam_size=4,
                            max_decoding_length=256):
            self.calls.append({"tokens": [list(t) for t in token_batch]})
            return [_FakeResult([]) for _ in token_batch]

    ct2 = types.ModuleType("ctranslate2")
    ct2.Translator = _EmptyTranslator
    monkeypatch.setitem(sys.modules, "ctranslate2", ct2)
    engine = CTranslate2NllbEngine(model_path=model_dir)
    engine.load()
    with pytest.raises(TranslationFailedError, match="empty hypothesis"):
        engine.translate("Hello")


def test_nllb_tokenizer_fallback(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)

    class _FallbackAutoTokenizer:
        @staticmethod
        def from_pretrained(name):
            if Path(name).is_dir():
                raise OSError("no tokenizer files in the CT2 directory")
            return _FakeTokenizer()

    transformers_mod = types.ModuleType("transformers")
    transformers_mod.AutoTokenizer = _FallbackAutoTokenizer
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)

    engine = CTranslate2NllbEngine(model_path=model_dir)
    engine.load()
    assert engine.is_loaded()
    assert engine.translate("Hello") == "Hello"


def test_nllb_tokenizer_fallback_disabled(monkeypatch, tmp_path):
    model_dir = _install_fakes(monkeypatch, tmp_path)

    class _FailingAutoTokenizer:
        @staticmethod
        def from_pretrained(name):
            raise OSError("no tokenizer anywhere")

    transformers_mod = types.ModuleType("transformers")
    transformers_mod.AutoTokenizer = _FailingAutoTokenizer
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)

    engine = CTranslate2NllbEngine(model_path=model_dir,
                                   tokenizer_fallback_repo="")
    with pytest.raises(EngineNotAvailableError, match="tokenizer"):
        engine.load()
