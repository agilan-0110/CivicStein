"""Section-aware, token-bounded chunking (Spec 06, Requirement 3). Pure; no I/O.

Within each section the text is split recursively: paragraphs, then sentences,
then words, then token windows (only for a single word above the budget).
Pieces are packed greedily up to `target` tokens; the next chunk starts with
the trailing pieces of the previous one totalling at most `overlap` tokens.
Overlap never crosses a section boundary. Every assembled chunk is measured
again with the same counter and repacked if joining changed its token count.
A chunk above `max_tokens` raises ChunkingError; text is never truncated.

`chunk_id` and `text_sha256` depend only on the Source id, chunker version,
ordinal, page range and text, so identical input gives identical ids.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.knowledge.parsing import ParsedDocument, Section
from app.knowledge.tokenizer import CONTENT_TOKEN_BUDGET, TokenCounter

CHUNKER_VERSION = "c1"
DEFAULT_TARGET_TOKENS = 200
DEFAULT_OVERLAP_TOKENS = 35
SECTION_SEPARATOR = " > "

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


class ChunkingError(Exception):
    """A chunk could not be kept within the token budget (a bug, never truncated)."""

    def __init__(self, code: str = "token_budget_violation") -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source_id: str
    ordinal: int
    section_path: str | None
    page_start: int | None
    page_end: int | None
    text: str
    text_sha256: str
    token_count: int
    chunker_version: str = CHUNKER_VERSION


@dataclass(frozen=True)
class _Atom:
    text: str
    page: int | None
    tokens: int
    glue: bool = False  # True: continues the previous atom without a space (token-window fragment)


def make_chunk_id(source_id: str, ordinal: int, page_start: int | None, page_end: int | None,
                  text_sha256: str, version: str = CHUNKER_VERSION) -> str:
    raw = f"{source_id}|{version}|{ordinal}|{page_start}|{page_end}|{text_sha256}"
    return "kc_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _join(atoms: Sequence[_Atom]) -> str:
    parts: list[str] = []
    for i, atom in enumerate(atoms):
        if i and not atom.glue:
            parts.append(" ")
        parts.append(atom.text)
    return "".join(parts)


def _token_windows(text: str, limit: int, counter: TokenCounter) -> list[str]:
    """Split text at token boundaries into pieces of at most `limit` tokens, losing no characters."""
    spans = counter.token_spans(text)
    if len(spans) <= limit:
        return [text]
    window = limit
    while True:
        pieces: list[str] = []
        for i in range(0, len(spans), window):
            start = 0 if i == 0 else spans[i][0]
            end = spans[i + window][0] if i + window < len(spans) else len(text)
            pieces.append(text[start:end])
        if all(counter.count(p) <= limit for p in pieces) or window == 1:
            break
        window = max(1, window // 2)
    out: list[str] = []
    for piece in pieces:
        # A single token window that still measures above the limit cannot be split further by tokens;
        # fall back to characters, which always terminates.
        if counter.count(piece) > limit and len(piece) > 1:
            middle = len(piece) // 2
            out += _token_windows(piece[:middle], limit, counter) + _token_windows(piece[middle:], limit, counter)
        else:
            out.append(piece)
    return out


def _atoms(text: str, page: int | None, counter: TokenCounter, target: int, max_tokens: int) -> list[_Atom]:
    n = counter.count(text)
    if n <= target:
        return [_Atom(text, page, n)]
    sentences = [s for s in _SENTENCE.split(text) if s.strip()]
    if len(sentences) > 1:
        return [a for s in sentences for a in _atoms(s, page, counter, target, max_tokens)]
    words = text.split()
    if len(words) > 1:
        out: list[_Atom] = []
        for word in words:
            out += _word_atoms(word, page, counter, max_tokens)
        return out
    return _word_atoms(text.strip(), page, counter, max_tokens)


def _word_atoms(word: str, page: int | None, counter: TokenCounter, max_tokens: int) -> list[_Atom]:
    n = counter.count(word)
    if n <= max_tokens:
        return [_Atom(word, page, n)]
    pieces = _token_windows(word, max_tokens, counter)
    return [_Atom(p, page, counter.count(p), glue=i > 0) for i, p in enumerate(pieces)]


def _carry(atoms: Sequence[_Atom], overlap: int, counter: TokenCounter) -> list[_Atom]:
    """Trailing atoms totalling at most `overlap` tokens; trailing words when the last atom is longer."""
    if overlap <= 0 or not atoms:
        return []
    carried: list[_Atom] = []
    total = 0
    for atom in reversed(atoms):
        if total + atom.tokens > overlap:
            break
        carried.insert(0, atom)
        total += atom.tokens
    # Never start an overlap in the middle of a glued word.
    while carried and carried[0].glue:
        carried.pop(0)
    if carried:
        return [_Atom(a.text, a.page, a.tokens, a.glue if i else False) for i, a in enumerate(carried)]
    last = atoms[-1]
    words = last.text.split()
    if last.glue or len(words) < 2:
        return []
    tail: list[str] = []
    for word in reversed(words[1:]):
        candidate = " ".join([word] + tail)
        if counter.count(candidate) > overlap:
            break
        tail.insert(0, word)
    if not tail:
        return []
    text = " ".join(tail)
    return [_Atom(text, last.page, counter.count(text))]


def _pack(atoms: Sequence[_Atom], counter: TokenCounter, target: int, overlap: int,
          max_tokens: int) -> list[list[_Atom]]:
    groups: list[list[_Atom]] = []
    current: list[_Atom] = []
    tokens = 0
    fresh = False  # current holds at least one atom that is not overlap
    for atom in atoms:
        if fresh and tokens + atom.tokens > target:
            groups.append(current)
            current = _carry(current, overlap, counter)
            tokens = sum(a.tokens for a in current)
            fresh = False
        if not fresh and current and tokens + atom.tokens > max_tokens:
            current, tokens = [], 0  # drop overlap that would push a large piece over the budget
        current.append(atom)
        tokens += atom.tokens
        fresh = True
    if fresh:
        groups.append(current)
    return groups


def _fit(group: list[_Atom], counter: TokenCounter, max_tokens: int) -> list[tuple[list[_Atom], str, int]]:
    """Re-measure a packed group; split it greedily by atoms when joining raised the count above budget."""
    text = _join(group)
    n = counter.count(text)
    if n <= max_tokens:
        return [(group, text, n)]
    out: list[tuple[list[_Atom], str, int]] = []
    current: list[_Atom] = []
    for atom in group:
        candidate = current + [atom]
        if current and counter.count(_join(candidate)) > max_tokens:
            out.append((current, _join(current), counter.count(_join(current))))
            current = [_Atom(atom.text, atom.page, atom.tokens)]
        else:
            current = candidate
    if current:
        out.append((current, _join(current), counter.count(_join(current))))
    return out


def chunk_sections(source_id: str, sections: Sequence[Section], counter: TokenCounter, *,
                   target: int = DEFAULT_TARGET_TOKENS, overlap: int = DEFAULT_OVERLAP_TOKENS,
                   max_tokens: int = CONTENT_TOKEN_BUDGET) -> list[Chunk]:
    """Split parsed sections into chunks whose content token count is between 1 and `max_tokens`."""
    if not 1 <= target <= max_tokens:
        raise ValueError("target must be between 1 and max_tokens")
    if not 0 <= overlap < target:
        raise ValueError("overlap must be between 0 and target - 1")
    if max_tokens > CONTENT_TOKEN_BUDGET:
        raise ValueError(f"max_tokens must not exceed {CONTENT_TOKEN_BUDGET}")
    chunks: list[Chunk] = []
    for section in sections:
        atoms: list[_Atom] = []
        for paragraph in section.paragraphs:
            text = " ".join(paragraph.text.split())
            if text:
                atoms += _atoms(text, paragraph.page_no, counter, target, max_tokens)
        path = SECTION_SEPARATOR.join(section.path) or None
        for group in _pack(atoms, counter, target, overlap, max_tokens):
            for members, text, n in _fit(group, counter, max_tokens):
                if n == 0:
                    continue  # no tokens: nothing the embedder could see
                if n > max_tokens:
                    raise ChunkingError()
                pages = [a.page for a in members if a.page is not None]
                start, end = (min(pages), max(pages)) if pages else (None, None)
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                ordinal = len(chunks)
                chunks.append(Chunk(
                    chunk_id=make_chunk_id(source_id, ordinal, start, end, digest),
                    source_id=source_id, ordinal=ordinal, section_path=path, page_start=start, page_end=end,
                    text=text, text_sha256=digest, token_count=n,
                ))
    return chunks


def chunk_document(doc: ParsedDocument, counter: TokenCounter, settings: object = None) -> list[Chunk]:
    """Chunk a parsed document with the KNOWLEDGE_CHUNK_* settings."""
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    return chunk_sections(
        doc.source_id, doc.sections, counter,
        target=settings.KNOWLEDGE_CHUNK_TARGET_TOKENS,  # type: ignore[attr-defined]
        overlap=settings.KNOWLEDGE_CHUNK_OVERLAP_TOKENS,  # type: ignore[attr-defined]
        max_tokens=settings.KNOWLEDGE_CHUNK_MAX_TOKENS,  # type: ignore[attr-defined]
    )
