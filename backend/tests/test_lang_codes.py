"""Tests for language-code helpers."""

import pytest

from app.utils.lang_codes import display_name, nllb_code, normalize_language


@pytest.mark.parametrize("alias,expected", [
    ("en", "en"), ("EN", "en"), ("eng", "en"), ("english", "en"),
    ("en-US", "en"), ("en_us", "en"), ("en-GB", "en"),
    ("fa", "fa"), ("FA", "fa"), ("fas", "fa"), ("per", "fa"), ("pes", "fa"),
    ("persian", "fa"), ("farsi", "fa"), ("fa-IR", "fa"), ("fa_ir", "fa"),
])
def test_normalize_language_aliases(alias, expected):
    assert normalize_language(alias) == expected


@pytest.mark.parametrize("bad", ["", "   ", "xx", "klingon", "fr", "12", None])
def test_normalize_language_rejects_unsupported(bad):
    with pytest.raises(ValueError):
        normalize_language(bad)


def test_nllb_flores_codes():
    assert nllb_code("en") == "eng_Latn"
    assert nllb_code("English") == "eng_Latn"
    assert nllb_code("fa") == "pes_Arab"  # Iranian Persian, per FLORES-200
    assert nllb_code("Persian") == "pes_Arab"


def test_display_names():
    assert display_name("en") == "English"
    assert display_name("farsi") == "Persian"


def test_nllb_code_rejects_unsupported_language():
    with pytest.raises(ValueError, match="unsupported language"):
        nllb_code("de")
