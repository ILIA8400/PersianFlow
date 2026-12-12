"""NLLB-200-distilled-600M translation engine backed by CTranslate2 (INT8 CPU).

Alternative engine to Ollama/TranslateGemma. CTranslate2 runs the model
in-process, which keeps memory usage low (INT8 weights are ~620 MB, total
runtime footprint ~1-1.5 GB) and makes batching efficient on CPU-only systems.

Notes:

* NLLB is a sentence-level MT model: the ``context`` parameter is accepted
  for interface compatibility but ignored (documented limitation).
* Heavy dependencies (ctranslate2, transformers, sentencepiece) are imported
  lazily inside ``load()`` so users of the Ollama or mock engines do not pay
  for them at import time.
* If the model directory has no tokenizer files (some pre-converted repos),
  the tokenizer is loaded from ``tokenizer_fallback_repo`` instead.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional, Sequence

from ..core.errors import EngineNotAvailableError, TranslationFailedError
from ..utils.lang_codes import nllb_code, normalize_language
from .base import TranslationEngine, validate_segment

logger = logging.getLogger(__name__)


class CTranslate2NllbEngine(TranslationEngine):
    """Meta NLLB-200-distilled-600M via CTranslate2 (default: INT8 on CPU)."""

    name = "nllb"

    def __init__(self, model_path, device: str = "cpu",
                 compute_type: str = "int8", beam_size: int = 2,
                 inter_threads: int = 1, intra_threads: Optional[int] = None,
                 max_batch_size: int = 16, max_input_chars: int = 5000,
                 max_decoding_length: int = 256,
                 tokenizer_fallback_repo: str = "facebook/nllb-200-distilled-600M") -> None:
        self.model_path = Path(model_path)
        self.device = device
        self.compute_type = compute_type
        self.beam_size = int(beam_size)
        self.inter_threads = int(inter_threads)
        self.intra_threads = intra_threads
        self.max_batch_size = int(max_batch_size)
        self.max_input_chars = int(max_input_chars)
        self.max_decoding_length = int(max_decoding_length)
        self.tokenizer_fallback_repo = tokenizer_fallback_repo
        self._translator = None
        self._tokenizer = None

    def load(self) -> None:
        if self.is_loaded():
            return
        try:
            import ctranslate2  # lazy by design: heavy optional dependency
            import transformers  # lazy by design: only the tokenizer is used
        except ImportError as exc:
            raise EngineNotAvailableError(
                "ctranslate2/transformers are not installed. "
                "Run: pip install -r requirements.txt"
            ) from exc

        if not self.model_path.exists():
            raise EngineNotAvailableError(
                f"NLLB model directory not found: {self.model_path}"
            )

        translator_kwargs = {
            "device": self.device,
            "compute_type": self.compute_type,
            "inter_threads": self.inter_threads,
        }
        if self.intra_threads:
            translator_kwargs["intra_threads"] = int(self.intra_threads)
        try:
            self._translator = ctranslate2.Translator(
                str(self.model_path), **translator_kwargs
            )
        except Exception as exc:  # pragma: no cover - depends on local files
            raise EngineNotAvailableError(
                f"failed to load the CTranslate2 model: {exc}"
            ) from exc

        try:
            self._tokenizer = transformers.AutoTokenizer.from_pretrained(
                str(self.model_path)
            )
        except Exception as exc:
            logger.debug("local tokenizer unavailable (%s); trying fallback %s",
                         exc, self.tokenizer_fallback_repo)
            if not self.tokenizer_fallback_repo:
                raise EngineNotAvailableError(
                    f"tokenizer files are missing in {self.model_path}"
                ) from exc
            try:
                self._tokenizer = transformers.AutoTokenizer.from_pretrained(
                    self.tokenizer_fallback_repo
                )
            except Exception as fallback_exc:
                raise EngineNotAvailableError(
                    f"could not load the NLLB tokenizer: {fallback_exc}"
                ) from fallback_exc

    def unload(self) -> None:
        self._translator = None
        self._tokenizer = None

    def is_loaded(self) -> bool:
        return self._translator is not None and self._tokenizer is not None

    def info(self) -> dict:
        return {
            **super().info(),
            "model": str(self.model_path),
            "device": self.device,
            "compute_type": self.compute_type,
            "beam_size": self.beam_size,
        }

    def translate(self, text: str, source_language: str = "en",
                  target_language: str = "fa",
                  context: Optional[str] = None) -> str:
        return self.translate_batch([text], source_language, target_language)[0]

    def translate_batch(self, texts: Sequence[str], source_language: str = "en",
                        target_language: str = "fa",
                        contexts: Optional[Sequence[Optional[str]]] = None
                        ) -> List[str]:
        texts = list(texts)
        if not texts:
            return []
        for text in texts:
            validate_segment(text, self.max_input_chars)
        self.ensure_loaded()
        if contexts is not None and any(context for context in contexts):
            logger.debug("NLLB is sentence-level: context values are ignored")

        src_code = nllb_code(source_language)
        tgt_code = nllb_code(target_language)

        token_batches = [self._tokenize(text, src_code) for text in texts]
        outputs: List[str] = []
        for chunk in _chunked(token_batches, self.max_batch_size):
            try:
                results = self._translator.translate_batch(
                    list(chunk),
                    target_prefix=[[tgt_code]] * len(chunk),
                    beam_size=self.beam_size,
                    max_decoding_length=self.max_decoding_length,
                )
            except Exception as exc:
                raise TranslationFailedError(
                    f"CTranslate2 translation failed: {exc}"
                ) from exc
            for result in results:
                hypotheses = getattr(result, "hypotheses", None)
                if not hypotheses or not hypotheses[0]:
                    raise TranslationFailedError("NLLB returned an empty hypothesis")
                tokens = list(hypotheses[0])
                if tokens[:1] == [tgt_code]:  # drop the target-language prefix token
                    tokens = tokens[1:]
                outputs.append(self._detokenize(tokens))
        return outputs

    def _tokenize(self, text: str, src_code: str) -> List[str]:
        # NLLB expects the source sequence as:
        #   [source_lang_code] ...word tokens... [</s>]
        # The language code and EOS are added explicitly instead of relying
        # on tokenizer internals: slow (sentencepiece) and fast tokenizers
        # handle src_lang prefixing differently across transformers versions.
        ids = self._tokenizer.encode(text, add_special_tokens=False)
        tokens = self._tokenizer.convert_ids_to_tokens(ids)
        return [src_code] + list(tokens) + [self._tokenizer.eos_token or "</s>"]

    def _detokenize(self, tokens: List[str]) -> str:
        # CTranslate2 returns token strings, transformers decode() wants ids.
        ids = self._tokenizer.convert_tokens_to_ids(tokens)
        return self._tokenizer.decode(ids, skip_special_tokens=True).strip()


def _chunked(items: Sequence, size: int):
    size = max(1, int(size))
    for start in range(0, len(items), size):
        yield items[start:start + size]
