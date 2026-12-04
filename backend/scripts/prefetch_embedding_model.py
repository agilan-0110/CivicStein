"""Download the MiniLM ONNX model and tokenizer into EMBEDDING_CACHE_DIR at build time (Phase 7).

Render's free instances have an ephemeral disk and restart after sleeping, so downloading the ~90 MB model on
the first request after every cold start would add tens of seconds. Running this in the build step stores the
model with the deployed code. It needs no database or secrets; it reads only EMBEDDING_MODEL and
EMBEDDING_CACHE_DIR from the environment (defaults match app/core/config.py).

Run from backend/:  python -m scripts.prefetch_embedding_model
"""

from __future__ import annotations

import os
import sys
import time

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_CACHE = ".cache/fastembed"


def main() -> int:
    from fastembed import TextEmbedding

    model = os.environ.get("EMBEDDING_MODEL") or DEFAULT_MODEL
    cache = os.environ.get("EMBEDDING_CACHE_DIR") or DEFAULT_CACHE
    start = time.perf_counter()
    vector = next(iter(TextEmbedding(model_name=model, cache_dir=cache, threads=1).embed(["warm-up"])))
    if len(vector) != 384:
        print(f"unexpected embedding size {len(vector)}", file=sys.stderr)
        return 1
    print(f"model {model} cached in {cache} ({time.perf_counter() - start:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
