"""Property tests for the chunker (Spec 06, Properties 1-3).

Uses the real MiniLM tokenizer when tokenizer.json is cached locally and the
deterministic approximate counter otherwise; the budget guarantee holds for
whichever counter the chunker is given.
"""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.knowledge import tokenizer as tok
from app.knowledge.chunking import chunk_sections
from app.knowledge.parsing import Paragraph, Section


def _counter() -> tok.TokenCounter:
    path, _ = tok.find_tokenizer_file("sentence-transformers/all-MiniLM-L6-v2", ".cache/fastembed")
    return tok.HFTokenCounter(path) if path is not None else tok.WhitespacePunctCounter()


COUNTER = _counter()
PROPERTY_SETTINGS = settings(
    max_examples=100, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.large_base_example],
)

_LATIN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789éü"
_PUNCT = ".,;:!?()-/%"
_TAMIL_LETTERS = [chr(c) for c in range(0x0B85, 0x0BBA) if chr(c).isalpha()]
_TAMIL_SIGNS = [chr(c) for c in (0x0BBE, 0x0BBF, 0x0BC0, 0x0BC1, 0x0BC2, 0x0BC6, 0x0BC7, 0x0BCD)]

latin_word = st.text(alphabet=_LATIN, min_size=1, max_size=14)
punct_word = st.tuples(latin_word, st.sampled_from(_PUNCT)).map("".join)
tamil_word = st.tuples(
    st.sampled_from(_TAMIL_LETTERS),
    st.lists(st.sampled_from(_TAMIL_LETTERS + _TAMIL_SIGNS), max_size=8).map("".join),
).map("".join)
long_word = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=300, max_size=2500)
word = st.one_of(latin_word, latin_word, punct_word, tamil_word, st.just("end."))
spacing = st.sampled_from([" ", " ", " ", "  ", "\n", "\t", " \n "])


@st.composite
def paragraph_text(draw) -> str:
    # Some paragraphs include very long words that exceed any token budget.
    element = st.one_of(word, word, word, word, long_word) if draw(st.booleans()) else word
    words = draw(st.lists(element, min_size=1, max_size=draw(st.sampled_from([5, 40, 300]))))
    out = [words[0]]
    for w in words[1:]:
        out.append(draw(spacing))
        out.append(w)
    return "".join(out)


@st.composite
def documents(draw) -> list[Section]:
    sections = []
    page = draw(st.integers(min_value=1, max_value=50))
    paged = draw(st.booleans())
    for _ in range(draw(st.integers(min_value=0, max_value=4))):
        path = tuple(draw(st.lists(st.text(alphabet=_LATIN + " ", min_size=1, max_size=20), max_size=2)))
        paragraphs = []
        for _ in range(draw(st.integers(min_value=0, max_value=4))):
            page += draw(st.integers(min_value=0, max_value=2))
            text = draw(st.one_of(paragraph_text(), st.just("   "), st.just("")))
            paragraphs.append(Paragraph(page if paged else None, text))
        sections.append(Section(path, tuple(paragraphs)))
    return sections


@st.composite
def budgets(draw) -> tuple[int, int, int]:
    if draw(st.booleans()):
        return 200, 35, 254
    max_tokens = draw(st.integers(min_value=16, max_value=254))
    target = draw(st.integers(min_value=8, max_value=max_tokens))
    overlap = draw(st.integers(min_value=0, max_value=min(35, target - 1)))
    return target, overlap, max_tokens


def _is_subsequence(needle: str, haystack: str) -> bool:
    it = iter(haystack)
    return all(ch in it for ch in needle)


# Feature: 06-knowledge-rag-graph, Property 1: Chunk token bound
@PROPERTY_SETTINGS
@given(documents(), budgets())
def test_property_1_chunk_token_bound(sections, budget):
    """**Validates: Requirements 3.1, 3.3, 3.4**"""
    target, overlap, max_tokens = budget
    chunks = chunk_sections("src", sections, COUNTER, target=target, overlap=overlap, max_tokens=max_tokens)
    for chunk in chunks:
        assert 1 <= chunk.token_count <= max_tokens
        assert COUNTER.count(chunk.text) == chunk.token_count


# Feature: 06-knowledge-rag-graph, Property 2: No text lost
@PROPERTY_SETTINGS
@given(documents(), budgets())
def test_property_2_no_text_lost(sections, budget):
    """**Validates: Requirements 3.2, 3.4, 3.6**"""
    target, overlap, max_tokens = budget
    chunks = chunk_sections("src", sections, COUNTER, target=target, overlap=overlap, max_tokens=max_tokens)
    input_pages = [p.page_no for s in sections for p in s.paragraphs if p.page_no is not None and p.text.strip()]
    for section in sections:
        path = " > ".join(section.path) or None
        own = [c for c in chunks if c.section_path == path]
        own_words = {w for c in own for w in c.text.split()}
        joined = "".join("".join(c.text.split()) for c in own)
        for paragraph in section.paragraphs:
            for w in paragraph.text.split():
                if COUNTER.count(w) <= max_tokens:
                    assert w in own_words, w
                else:
                    assert _is_subsequence(w, joined)
    for chunk in chunks:
        if chunk.page_start is None:
            assert chunk.page_end is None
            continue
        assert chunk.page_start <= chunk.page_end
        assert min(input_pages) <= chunk.page_start and chunk.page_end <= max(input_pages)


# Feature: 06-knowledge-rag-graph, Property 3: Deterministic chunk identity
@PROPERTY_SETTINGS
@given(documents(), budgets())
def test_property_3_deterministic_chunk_identity(sections, budget):
    """**Validates: Requirements 3.5**"""
    target, overlap, max_tokens = budget
    first = chunk_sections("src", sections, COUNTER, target=target, overlap=overlap, max_tokens=max_tokens)
    second = chunk_sections("src", sections, COUNTER, target=target, overlap=overlap, max_tokens=max_tokens)
    assert [(c.chunk_id, c.text_sha256) for c in first] == [(c.chunk_id, c.text_sha256) for c in second]
    assert len({c.chunk_id for c in first}) == len(first)
