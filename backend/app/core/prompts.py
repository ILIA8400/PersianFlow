"""Versioned, configurable translation prompt templates.

``v1`` reproduces the official TranslateGemma prompt guide published with the
Ollama model library (https://ollama.com/library/translategemma). Per that
guide there must be exactly two blank lines between the instruction block and
the text to translate, and the model must return only the translation.

``v2`` keeps the official structure but adds subtitle-specific guidance
(concise on-screen style, preserve names/technical terms) and an optional
context block filled when the caller passes previously translated lines.

The active template is selected through configuration (``prompt_version``) so
prompts can be tuned without touching engine code, and the version identifier
will be part of the Phase 2 translation-cache key.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from .errors import ConfigError
from ..utils.lang_codes import display_name, normalize_language

OFFICIAL_TRANSLATEGEMMA_V1 = (
    "You are a professional {SOURCE_LANG} ({SOURCE_CODE}) to {TARGET_LANG} "
    "({TARGET_CODE}) translator. Your goal is to accurately convey the meaning "
    "and nuances of the original {SOURCE_LANG} text while adhering to "
    "{TARGET_LANG} grammar, vocabulary, and cultural sensitivities.\n"
    "\n"
    "Produce only the {TARGET_LANG} translation, without any additional "
    "explanations or commentary. Please translate the following {SOURCE_LANG} "
    "text into {TARGET_LANG}:\n"
    "\n"
    "\n"
    "{TEXT}"
)

SUBTITLE_V2 = (
    "You are a professional {SOURCE_LANG} ({SOURCE_CODE}) to {TARGET_LANG} "
    "({TARGET_CODE}) translator producing on-screen subtitles for videos. "
    "Your goal is to accurately convey the meaning and nuances of the original "
    "{SOURCE_LANG} text while adhering to {TARGET_LANG} grammar, vocabulary, "
    "and cultural sensitivities.{CONTEXT_BLOCK}\n"
    "Keep the translation concise so it reads well as an on-screen subtitle. "
    "Preserve names, technical terminology, and programming keywords.\n"
    "\n"
    "Produce only the {TARGET_LANG} translation, without any additional "
    "explanations or commentary. Please translate the following {SOURCE_LANG} "
    "text into {TARGET_LANG}:\n"
    "\n"
    "\n"
    "{TEXT}"
)

PROMPT_REGISTRY = {
    "v1": OFFICIAL_TRANSLATEGEMMA_V1,
    "v2": SUBTITLE_V2,
}

REQUIRED_PLACEHOLDER = "{TEXT}"
_PLACEHOLDER_PATTERN = re.compile(r"\{[A-Z_]+\}")
ALLOWED_PLACEHOLDERS = {
    "{SOURCE_LANG}", "{SOURCE_CODE}", "{TARGET_LANG}", "{TARGET_CODE}",
    "{TEXT}", "{CONTEXT_BLOCK}",
}
_MAX_CONTEXT_CHARS = 400


def get_prompt_template(version: str = "v1",
                        custom_prompt_file: Optional[str] = None) -> str:
    """Return the prompt template for ``version`` or a custom file template."""
    if custom_prompt_file:
        try:
            template = Path(custom_prompt_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigError(f"cannot read custom prompt file: {exc}") from exc
        validate_prompt_template(template, f"custom prompt file {custom_prompt_file}")
        return template
    try:
        return PROMPT_REGISTRY[version]
    except KeyError:
        available = ", ".join(sorted(PROMPT_REGISTRY))
        raise ConfigError(
            f"unknown prompt version '{version}'. Available: {available} "
            "(or set 'custom_prompt_file' in the config)"
        ) from None


def validate_prompt_template(template: str, source: str = "template") -> None:
    """Check that a template only uses supported placeholders."""
    if REQUIRED_PLACEHOLDER not in template:
        raise ConfigError(f"{source} must contain the {{TEXT}} placeholder")
    for match in _PLACEHOLDER_PATTERN.findall(template):
        if match not in ALLOWED_PLACEHOLDERS:
            raise ConfigError(f"{source} uses unsupported placeholder {match}")


def build_prompt(template: str, text: str, source_language: str,
                 target_language: str, context: Optional[str] = None) -> str:
    """Render ``template`` with language metadata and the text to translate.

    ``context`` (previously translated lines) is only rendered when the
    template defines ``{CONTEXT_BLOCK}``; the official v1 template has no
    context slot, so context is ignored there by design.
    """
    source_language = normalize_language(source_language)
    target_language = normalize_language(target_language)
    context_block = ""
    if context and str(context).strip():
        trimmed = str(context).strip()[:_MAX_CONTEXT_CHARS]
        context_block = (
            f' For continuity, the previously translated lines were: "{trimmed}".'
        )
    values = {
        "SOURCE_LANG": display_name(source_language),
        "SOURCE_CODE": source_language,
        "TARGET_LANG": display_name(target_language),
        "TARGET_CODE": target_language,
        "TEXT": text,
    }
    if "{CONTEXT_BLOCK}" in template:
        values["CONTEXT_BLOCK"] = context_block
    try:
        return template.format(**values)
    except KeyError as exc:
        raise ConfigError(f"prompt template has an unsupported placeholder: {exc}") from exc
