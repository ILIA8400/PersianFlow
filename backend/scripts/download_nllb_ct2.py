#!/usr/bin/env python3
"""Download a pre-converted NLLB-200-distilled-600M CTranslate2 INT8 model.

Usage (from the backend directory):

    python scripts/download_nllb_ct2.py
    python scripts/download_nllb_ct2.py --repo someuser/some-nllb-ct2 --dir ../models/other

Default repository: mydubber-org/nllb-200-distilled-600M-ct2-int8
(NLLB-200 distilled 600M converted for CTranslate2 with INT8 weights,
~620 MB). If the model directory contains no tokenizer files, the engine
loads the tokenizer from the official Meta repository instead
(see NllbSettings.tokenizer_fallback_repo in app/core/config.py).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_REPO = "mydubber-org/nllb-200-distilled-600M-ct2-int8"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = PROJECT_ROOT / "models" / "nllb-200-distilled-600M-ct2-int8"

MiB = 1024 * 1024


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Download a pre-converted NLLB CTranslate2 INT8 model",
    )
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--dir", default=str(DEFAULT_DIR))
    args = parser.parse_args(argv)

    from huggingface_hub import snapshot_download

    target = Path(args.dir)
    print(f"Downloading {args.repo} -> {target}")
    print("This downloads ~620 MB. Do not close the terminal.")
    path = Path(snapshot_download(repo_id=args.repo, local_dir=str(target)))

    files = sorted(f for f in path.rglob("*") if f.is_file())
    for f in files:
        print(f"  {f.stat().st_size / MiB:9.1f} MB  {f.relative_to(path)}")
    total_mb = sum(f.stat().st_size for f in files) / MiB
    print(f"Total: {total_mb:.1f} MB in {path}")

    if not any(f.name == "model.bin" for f in files):
        print("WARNING: model.bin not found - this does not look like a "
              "CTranslate2 model directory", file=sys.stderr)
        return 1
    if not any(f.name in {"sentencepiece.bpe.model", "tokenizer.json"}
               for f in files):
        print("NOTE: no tokenizer files found; the engine will fall back to "
              "'facebook/nllb-200-distilled-600M' for the tokenizer.")
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
