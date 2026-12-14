#!/usr/bin/env python3
"""Run the local API server (Phase 3).

Binds to 127.0.0.1 ONLY - the extension talks to it on the same machine,
and uses local models unless a client opts into cloud translation.

Usage (from the backend directory):

    python scripts/run_server.py
    python scripts/run_server.py --port 8000 --engine mock

Engine selection:

    --engine ollama    TranslateGemma 4B via the local Ollama service
    --engine nllb      NLLB-600M INT8 via CTranslate2 (in-process)
    --engine mock      offline test double (no model, no network)

The default engine comes from backend/config.json (see config.example.json).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/

from app.core.config import load_config   # noqa: E402
from app.server.main import create_app    # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address (default: 127.0.0.1 - keep local)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--config",
                        help="path to config.json (default: backend/config.json)")
    parser.add_argument("--engine", choices=("ollama", "nllb", "mock"),
                        help="override the default engine for this run")
    args = parser.parse_args()

    config = load_config(args.config)
    if args.engine:
        config.default_engine = args.engine
    app = create_app(config)

    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port,
                log_level="info", reload=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
