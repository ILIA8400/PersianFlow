"""Language code helpers.

The application uses ISO 639-1 codes internally (``en``, ``fa``) and maps them
to model-specific codes:

* CTranslate2/NLLB uses FLORES-200 codes (``eng_Latn``, ``pes_Arab``).
  Reference: https://github.com/facebookresearch/flores/blob/main/flores200/README.md
* TranslateGemma (Ollama) uses ISO 639-1 codes directly (``en``, ``fa``).
"""

from __future__ import annotations

_ALIASES = {
    # English
    "en": "en", "eng": "en", "english": "en",
    "en-us": "en", "en_us": "en", "en-gb": "en", "en_gb": "en",
    # Persian (Farsi)
    "fa": "fa", "fas": "fa", "per": "fa", "pes": "fa",
    "persian": "fa", "farsi": "fa", "fa-ir": "fa", "fa_ir": "fa",
}

_FLORES200_CODES = {
    "en": "eng_Latn",
    "fa": "pes_Arab",  # Iranian Persian, per the FLORES-200 language list
}

_DISPLAY_NAMES = {
    "en": "English",
    "fa": "Persian",
}


def normalize_language(lang: str) -> str:
    """Normalize any supported alias to the internal code ('en' or 'fa')."""
    if not isinstance(lang, str) or not lang.strip():
        raise ValueError("language code must be a non-empty string")
    key = lang.strip().lower()
    if key not in _ALIASES:
        raise ValueError(f"unsupported language '{lang}'. Supported: en, fa")
    return _ALIASES[key]


def nllb_code(lang: str) -> str:
    """Return the FLORES-200 code used by NLLB (e.g. 'fa' -> 'pes_Arab')."""
    return _FLORES200_CODES[normalize_language(lang)]


def display_name(lang: str) -> str:
    """Human-readable language name used in prompts ('fa' -> 'Persian')."""
    return _DISPLAY_NAMES[normalize_language(lang)]
