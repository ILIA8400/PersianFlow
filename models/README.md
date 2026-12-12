# Models directory

Downloaded AI model files live here. They are large binary artifacts and are
**never committed to git** (see the root `.gitignore`).

## NLLB-200-distilled-600M (CTranslate2 INT8) — engine: `nllb`

- Download: `python scripts/download_nllb_ct2.py` (from `backend/`)
- Size on disk: ~620 MB (INT8 weights)
- Runtime RAM: ~1-1.5 GB total on CPU
- License: CC-BY-NC 4.0 (Meta NLLB-200 license — non-commercial use)
- Default location: `models/nllb-200-distilled-600M-ct2-int8/`
- Alternative: convert the original Meta weights yourself with
  `python scripts/convert_nllb_to_ct2.py` (downloads ~2.4 GB fp32 first)

## TranslateGemma 4B — engine: `ollama`

- Not stored in this folder: Ollama manages its own model directory
  (usually `C:\Users\<you>\.ollama\models` on Windows)
- Download: `ollama pull translategemma:4b`
- Size: ~3.3 GB download, ~8 GB RAM recommended, 128K context
- License: Gemma Terms of Use
- Requires the Ollama service to run: https://ollama.com/download
