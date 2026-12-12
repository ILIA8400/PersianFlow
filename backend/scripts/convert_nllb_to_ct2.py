#!/usr/bin/env python3
"""Convert facebook/nllb-200-distilled-600M to a CTranslate2 INT8 model.

Optional alternative to downloading a pre-converted INT8 model: convert the
official Meta weights yourself. This first downloads ~2.4 GB of fp32 weights,
so it needs more disk space and time; the resulting INT8 model is equivalent
to the pre-converted one.

Requirements: pip install ctranslate2 transformers sentencepiece torch
(torch is only needed for the conversion, not for the engine itself).

Usage (from the backend directory):

    python scripts/convert_nllb_to_ct2.py --output ../models/nllb-200-distilled-600M-ct2-int8
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_SOURCE = "facebook/nllb-200-distilled-600M"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "models" / "nllb-200-distilled-600M-ct2-int8"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert NLLB-200-distilled-600M to CTranslate2 INT8",
    )
    parser.add_argument("--source", default=DEFAULT_SOURCE,
                        help="Hugging Face model id or local directory with original weights")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--quantization", default="int8",
                        choices=["int8", "int8_float16", "float16", "float32"])
    args = parser.parse_args(argv)

    import ctranslate2

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    print(f"Converting {args.source} -> {output}")
    print(f"Quantization: {args.quantization} (downloads ~2.4 GB on first run)")
    converter = ctranslate2.converters.TransformersConverter(args.source)
    converter.convert(str(output), force=True, quantization=args.quantization)
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
