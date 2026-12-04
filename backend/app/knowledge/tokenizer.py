"""MiniLM word-piece token counting for chunking (Spec 06, Requirement 3.1).

fastembed loads `tokenizer.json` with truncation at 256 tokens and a template
that adds `[CLS]` and `[SEP]`, so chunk content above 254 tokens would be cut
silently at embedding time. The chunker therefore measures content with the
same tokenizer file, with truncation and padding disabled and special tokens
excluded, against a budget of 254.

The tokenizer file is read from the fastembed cache (EMBEDDING_CACHE_DIR, the
FASTEMBED_CACHE_PATH environment variable, or fastembed's default
`%TEMP%/fastembed_cache`). When it is missing, `get_token_counter()` raises
TokenizerUnavailable naming the searched directories, unless `download=True`
asks the embedder to fetch the model once.

`WhitespacePunctCounter` is an approximate deterministic counter for tests
only; the chunker's budget guarantee holds for whichever counter it is given.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Protocol

# fastembed model repository for the configured sentence-transformers model id.
FASTEMBED_REPOS = {
    "sentence-transformers/all-MiniLM-L6-v2": "qdrant/all-MiniLM-L6-v2-onnx",
}
MINILM_MAX_LENGTH = 256
SPECIAL_TOKENS = 2  # [CLS] and [SEP]
CONTENT_TOKEN_BUDGET = MINILM_MAX_LENGTH - SPECIAL_TOKENS

_BACKEND_DIR = Path(__file__).resolve().parents[2]


class TokenizerUnavailable(RuntimeError):
    """The MiniLM tokenizer file could not be found or loaded."""


class TokenCounter(Protocol):
    name: str

    def count(self, text: str) -> int:
        """Number of content tokens, excluding special tokens."""

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        """Character (start, end) offsets of each content token, in order."""


class HFTokenCounter:
    """Counts with a Hugging Face `tokenizers` tokenizer.json (no truncation, no padding)."""

    def __init__(self, path: Path) -> None:
        from tokenizers import Tokenizer

        try:
            tokenizer = Tokenizer.from_file(str(path))
        except Exception as exc:  # noqa: BLE001 - surface as a clear configuration error
            raise TokenizerUnavailable(f"cannot load tokenizer file {path}: {type(exc).__name__}") from None
        tokenizer.no_truncation()
        tokenizer.no_padding()
        self._tokenizer = tokenizer
        self._lock = threading.Lock()
        self.path = path
        self.name = f"hf:{path.parent.parent.parent.name}"

    def _encode(self, text: str) -> Any:
        with self._lock:
            return self._tokenizer.encode(text, add_special_tokens=False)

    def count(self, text: str) -> int:
        return len(self._encode(text).ids) if text else 0

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        return [tuple(span) for span in self._encode(text).offsets] if text else []

    def count_with_special_tokens(self, text: str) -> int:
        with self._lock:
            return len(self._tokenizer.encode(text, add_special_tokens=True).ids)


_APPROX_TOKEN = re.compile(r"\w{1,4}|[^\w\s]", re.UNICODE)


class WhitespacePunctCounter:
    """Deterministic approximate counter for tests: up to 4 word characters or one symbol per token."""

    name = "approx:whitespace-punct"

    def count(self, text: str) -> int:
        return sum(1 for _ in _APPROX_TOKEN.finditer(text or ""))

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        return [m.span() for m in _APPROX_TOKEN.finditer(text or "")]


def _cache_dirs(cache_dir: str | None) -> list[Path]:
    dirs: list[Path] = []
    if cache_dir:
        configured = Path(cache_dir)
        dirs += [configured] if configured.is_absolute() else [Path.cwd() / configured, _BACKEND_DIR / configured]
    env = os.environ.get("FASTEMBED_CACHE_PATH")
    if env:
        dirs.append(Path(env))
    dirs.append(Path(tempfile.gettempdir()) / "fastembed_cache")
    unique: list[Path] = []
    for d in dirs:
        resolved = d.resolve()
        if resolved not in unique:
            unique.append(resolved)
    return unique


def find_tokenizer_file(model_name: str, cache_dir: str | None) -> tuple[Path | None, list[Path]]:
    """Locate tokenizer.json for the model in the fastembed caches. Returns (path or None, searched dirs)."""
    repo = FASTEMBED_REPOS.get(model_name)
    if repo is None:
        raise TokenizerUnavailable(f"no known fastembed tokenizer for embedding model {model_name!r}")
    folder = "models--" + repo.replace("/", "--")
    searched = _cache_dirs(cache_dir)
    for base in searched:
        matches = sorted((base / folder / "snapshots").glob("*/tokenizer.json"))
        if matches:
            return matches[-1], searched
    return None, searched


_counter: TokenCounter | None = None
_counter_lock = threading.Lock()


def get_token_counter(*, download: bool = False, settings: Any = None) -> TokenCounter:
    """The cached MiniLM counter. With `download=True` a missing file triggers one model download."""
    global _counter
    if _counter is not None:
        return _counter
    with _counter_lock:
        if _counter is not None:
            return _counter
        if settings is None:
            from app.core.config import get_settings

            settings = get_settings()
        path, searched = find_tokenizer_file(settings.EMBEDDING_MODEL, settings.EMBEDDING_CACHE_DIR)
        if path is None and download:
            from app.intelligence.embeddings import FastEmbedEmbedder

            FastEmbedEmbedder(settings.EMBEDDING_MODEL, settings.EMBEDDING_CACHE_DIR).embed(["tokenizer warm-up"])
            path, searched = find_tokenizer_file(settings.EMBEDDING_MODEL, settings.EMBEDDING_CACHE_DIR)
        if path is None:
            raise TokenizerUnavailable(
                "MiniLM tokenizer.json not found; searched " + ", ".join(str(d) for d in searched)
                + ". Run ingestion once with model download enabled or set EMBEDDING_CACHE_DIR."
            )
        _counter = HFTokenCounter(path)
        return _counter


def reset_token_counter() -> None:
    """Forget the cached counter (tests)."""
    global _counter
    with _counter_lock:
        _counter = None
