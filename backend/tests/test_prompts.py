"""Tests for the versioned prompt template system."""

import pytest

from app.core.errors import ConfigError
from app.core.prompts import (
    OFFICIAL_TRANSLATEGEMMA_V1,
    SUBTITLE_V2,
    build_prompt,
    get_prompt_template,
    validate_prompt_template,
)


def test_registry_returns_versions():
    assert get_prompt_template("v1") is OFFICIAL_TRANSLATEGEMMA_V1
    assert get_prompt_template("v2") is SUBTITLE_V2


def test_unknown_version_rejected():
    with pytest.raises(ConfigError, match="unknown prompt version"):
        get_prompt_template("v99")


def test_v1_official_structure():
    # Official TranslateGemma guide: exactly two blank lines before the text.
    assert "into {TARGET_LANG}:\n\n\n{TEXT}" in OFFICIAL_TRANSLATEGEMMA_V1
    # The official v1 template has no context slot by design.
    assert "{CONTEXT_BLOCK}" not in OFFICIAL_TRANSLATEGEMMA_V1


def test_v2_subtitle_guidance_and_context_slot():
    assert "{CONTEXT_BLOCK}" in SUBTITLE_V2
    assert "on-screen subtitles" in SUBTITLE_V2
    assert "Preserve names, technical terminology" in SUBTITLE_V2


def test_build_prompt_v1_rendering():
    prompt = build_prompt(OFFICIAL_TRANSLATEGEMMA_V1, "Hello world", "en", "fa")
    assert prompt.startswith(
        "You are a professional English (en) to Persian (fa) translator."
    )
    assert prompt.endswith("Hello world")
    assert "into Persian:\n\n\nHello world" in prompt


def test_build_prompt_accepts_language_aliases():
    prompt = build_prompt(OFFICIAL_TRANSLATEGEMMA_V1, "Hi", "English", "Farsi")
    assert "English (en) to Persian (fa)" in prompt


def test_build_prompt_ignores_context_for_v1():
    without = build_prompt(OFFICIAL_TRANSLATEGEMMA_V1, "Hi", "en", "fa")
    with_context = build_prompt(OFFICIAL_TRANSLATEGEMMA_V1, "Hi", "en", "fa",
                                context="previous line")
    assert without == with_context


def test_build_prompt_renders_context_for_v2():
    prompt = build_prompt(SUBTITLE_V2, "Hi", "en", "fa", context="previous line")
    assert 'the previously translated lines were: "previous line"' in prompt


def test_context_is_trimmed_to_limit():
    prompt = build_prompt(SUBTITLE_V2, "Hi", "en", "fa", context="x" * 1000)
    assert "x" * 400 in prompt
    assert "x" * 401 not in prompt


def test_build_prompt_rejects_unknown_language():
    with pytest.raises(ValueError, match="unsupported language"):
        build_prompt(OFFICIAL_TRANSLATEGEMMA_V1, "Hi", "en", "de")


def test_validate_prompt_template_rules():
    with pytest.raises(ConfigError, match=r"\{TEXT\}"):
        validate_prompt_template("just translate this", "tpl")
    with pytest.raises(ConfigError, match="unsupported placeholder"):
        validate_prompt_template("translate {BOGUS} {TEXT}", "tpl")
    # allowed placeholders pass
    validate_prompt_template("Translate {SOURCE_CODE} to {TARGET_CODE}: {TEXT}")


def test_custom_prompt_file(tmp_path):
    path = tmp_path / "custom.txt"
    path.write_text(
        "Translate {SOURCE_LANG} to {TARGET_LANG} now:\n\n\n{TEXT}",
        encoding="utf-8",
    )
    template = get_prompt_template("ignored", custom_prompt_file=str(path))
    assert "Translate {SOURCE_LANG}" in template
    rendered = build_prompt(template, "Hi", "en", "fa")
    assert rendered.endswith("Hi")


def test_missing_custom_prompt_file(tmp_path):
    with pytest.raises(ConfigError, match="cannot read custom prompt file"):
        get_prompt_template("ignored",
                            custom_prompt_file=str(tmp_path / "missing.txt"))
