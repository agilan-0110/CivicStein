"""Document parsing for ingestion (Spec 06, Requirement 2).

PDF text is extracted one page at a time with pypdf; Markdown, HTML and plain
text use the standard library and have null page numbers. Output is a list of
sections (heading path plus paragraphs tagged with their page) for the
chunker, and per-page character statistics.

Headings come from Markdown `#` lines, HTML `h1`-`h4`, and in PDF text from
numbered, chapter-like or upper-case lines (heuristics; see `heading_level`).
Running headers and footers that repeat on more than 30% of PDF pages, and
bare page numbers at the top or bottom of a page, are dropped before heading
detection. Text is NFC-normalized, line-end hyphenation is joined, whitespace
is collapsed and casing is kept.

Parsing never reads metadata from the documents for citation purposes; title,
publisher and the rest come from sources.json.
"""

from __future__ import annotations

import html.parser
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PARSER_VERSION = "p1"
RUNNING_HEADER_SHARE = 0.30
RUNNING_HEADER_MIN_PAGES = 4
EDGE_LINES = 2  # lines at the top and bottom of a page considered for running headers
MAX_HEADING_CHARS = 90
MIN_HEADING_CHARS = 3
MAX_HEADING_WORDS = 12
MAX_HEADING_DEPTH = 4

MARKDOWN_SUFFIXES = {".md", ".markdown"}
HTML_SUFFIXES = {".html", ".htm"}
TEXT_SUFFIXES = {".txt"}

logging.getLogger("pypdf").setLevel(logging.ERROR)

_WS = re.compile(r"[ \t\f\v\u00a0]+")
_ALL_WS = re.compile(r"\s+")
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
_BLANK_LINES = re.compile(r"\n\s*\n")
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CHAPTER = re.compile(r"^(chapter|section|part|annex|annexure|appendix)\b", re.IGNORECASE)
# "4.4.2 Title" is a heading; "1. Item" (trailing dot) is a list item, not a heading.
_NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,3}){0,3})\s+[A-Z]")
# Some PDFs expose unmapped glyphs as names like "/G33/G2E" (hex character codes "3.").
_GLYPH_RUN = re.compile(r"(?:/G[0-9A-F]{2}){2,}")
_PAGE_NUMBER = re.compile(r"^\W*(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\W*$", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")


class ParseError(Exception):
    """A document could not be parsed. `code` is a stable error code; `details` holds safe statistics."""

    def __init__(self, code: str, **details: Any) -> None:
        super().__init__(code)
        self.code = code
        self.details = details


@dataclass(frozen=True)
class Paragraph:
    page_no: int | None
    text: str


@dataclass(frozen=True)
class Section:
    path: tuple[str, ...]
    paragraphs: tuple[Paragraph, ...]


@dataclass(frozen=True)
class PageText:
    page_no: int | None
    text: str


@dataclass
class ParsedDocument:
    source_id: str
    kind: str  # pdf | markdown | html | text
    sections: list[Section]
    pages: list[PageText]
    total_pages: int | None
    pages_parsed: int | None
    page_limit: int | None
    parser_version: str
    total_chars: int = 0
    page_errors: int = 0
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def avg_chars_per_page(self) -> float:
        return self.total_chars / max(1, self.pages_parsed or 1)


# --------------------------------------------------------------------------- text helpers


def _decode_glyph_run(match: re.Match[str]) -> str:
    chars = [chr(int(code, 16)) for code in match.group(0).split("/G")[1:]]
    return "".join(chars) if all(c.isprintable() for c in chars) else match.group(0)


def clean_text(text: str) -> str:
    """NFC, decode hex glyph-name runs, join hyphenated line breaks, collapse horizontal whitespace.

    Keeps line breaks and casing.
    """
    text = unicodedata.normalize("NFC", text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _GLYPH_RUN.sub(_decode_glyph_run, text)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    return "\n".join(_WS.sub(" ", line).strip() for line in text.split("\n"))


def collapse(text: str) -> str:
    return _ALL_WS.sub(" ", text).strip()


def heading_level(line: str, *, previous_numbered_level: int | None = None) -> int | None:
    """Heading level (1-4) of a PDF text line, or None when it is body text.

    A heading has 3-90 characters, at most 12 words, does not end with `.`, `,`
    or `;`, and is chapter-like (level 1), numbered (`4.4.2 Title` is level 3)
    or mostly upper case with at least two words (one level below the last
    numbered or chapter heading).
    """
    line = line.strip()
    if not MIN_HEADING_CHARS <= len(line) <= MAX_HEADING_CHARS or line[-1] in ".,;":
        return None
    if len(line.split()) > MAX_HEADING_WORDS:
        return None
    if _CHAPTER.match(line):
        return 1
    numbered = _NUMBERED.match(line)
    if numbered:
        return min(MAX_HEADING_DEPTH, numbered.group(1).count(".") + 1)
    letters = [c for c in line if c.isalpha()]
    visible = [c for c in line if not c.isspace()]
    words = [w for w in line.split() if sum(c.isalpha() for c in w) >= 2]
    if (len(words) >= 2 and len(letters) >= 4 and len(letters) >= 0.6 * len(visible)
            and sum(c.isupper() for c in letters) >= 0.8 * len(letters)):
        return min(MAX_HEADING_DEPTH, (previous_numbered_level or 0) + 1)
    return None


class _SectionBuilder:
    """Collects headings and paragraphs into sections with a heading path."""

    def __init__(self, *, merge_headings: bool = False) -> None:
        self.sections: list[Section] = []
        self._path: list[tuple[int, str]] = []
        self._paragraphs: list[Paragraph] = []
        self._pending_heading = False
        self._merge = merge_headings

    def heading(self, level: int, title: str) -> None:
        title = collapse(title)
        if not title:
            return
        if (self._merge and self._pending_heading and self._path and self._path[-1][0] == level
                and not self._paragraphs):
            # Consecutive same-level heading lines with no body between form one title.
            self._path[-1] = (level, f"{self._path[-1][1]} {title}"[:200])
            return
        self._flush()
        while self._path and self._path[-1][0] >= level:
            self._path.pop()
        self._path.append((level, title))
        self._pending_heading = True

    def paragraph(self, page_no: int | None, text: str) -> None:
        text = collapse(text)
        if text:
            self._paragraphs.append(Paragraph(page_no, text))
            self._pending_heading = False

    def _flush(self) -> None:
        if self._paragraphs:
            self.sections.append(Section(tuple(t for _, t in self._path), tuple(self._paragraphs)))
            self._paragraphs = []

    def finish(self) -> list[Section]:
        self._flush()
        return self.sections


def _paragraph_blocks(text: str) -> Iterator[str]:
    for block in _BLANK_LINES.split(text):
        if block.strip():
            yield block


# --------------------------------------------------------------------------- PDF


def _edge_key(line: str) -> str:
    return _DIGITS.sub("#", collapse(line).lower())


def running_header_keys(pages: list[list[str]]) -> set[str]:
    """Normalized top/bottom lines repeated on more than 30% of pages (digits ignored)."""
    if len(pages) < RUNNING_HEADER_MIN_PAGES:
        return set()
    counts: Counter[str] = Counter()
    for lines in pages:
        edge = [l for l in lines[:EDGE_LINES] + lines[-EDGE_LINES:] if l.strip()]
        counts.update({_edge_key(l) for l in edge})
    threshold = RUNNING_HEADER_SHARE * len(pages)
    return {key for key, n in counts.items() if n > threshold and key}


def _strip_page_edges(lines: list[str], header_keys: set[str]) -> list[str]:
    lines = list(lines)
    edge_positions = set(range(min(EDGE_LINES, len(lines)))) | set(range(max(0, len(lines) - EDGE_LINES), len(lines)))
    keep = []
    for i, line in enumerate(lines):
        if i in edge_positions and line.strip() and (
            _edge_key(line) in header_keys or _PAGE_NUMBER.match(line.strip())
        ):
            continue
        keep.append(line)
    return keep


def _pypdf_version() -> str:
    import pypdf

    return pypdf.__version__


def _extract_pdf_pages(path: Path, page_limit: int | None) -> tuple[list[str], int, int]:
    with path.open("rb") as fh:
        head = fh.read(1024)
    if b"%PDF-" not in head:
        raise ParseError("invalid_format")
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            reader.decrypt("")
        total = len(reader.pages)
    except Exception as exc:  # noqa: BLE001 - any reader failure is a parse failure
        raise ParseError("parse_failed", error=type(exc).__name__) from None
    count = min(total, page_limit) if page_limit else total
    texts: list[str] = []
    errors = 0
    for index in range(count):
        try:
            texts.append(clean_text(reader.pages[index].extract_text() or ""))
        except Exception:  # noqa: BLE001 - one bad page must not stop the document
            errors += 1
            texts.append("")
    return texts, total, errors


def parse_pdf(path: Path, source_id: str, *, page_limit: int | None = None) -> ParsedDocument:
    texts, total, errors = _extract_pdf_pages(path, page_limit)
    page_lines = [t.split("\n") for t in texts]
    header_keys = running_header_keys(page_lines)
    builder = _SectionBuilder(merge_headings=True)
    numbered_level: int | None = None
    pages: list[PageText] = []
    for page_no, lines in enumerate(page_lines, start=1):
        pages.append(PageText(page_no, collapse(texts[page_no - 1])))
        body: list[str] = []
        for line in _strip_page_edges(lines, header_keys) + [""]:
            level = heading_level(line, previous_numbered_level=numbered_level) if line.strip() else None
            if level is None and line.strip():
                body.append(line)
                continue
            if body:
                builder.paragraph(page_no, "\n".join(body))
                body = []
            if level is not None:
                stripped = line.strip()
                if _CHAPTER.match(stripped) or _NUMBERED.match(stripped):
                    numbered_level = level
                builder.heading(level, stripped)
    doc = ParsedDocument(
        source_id=source_id, kind="pdf", sections=builder.finish(), pages=pages, total_pages=total,
        pages_parsed=len(texts), page_limit=page_limit, parser_version=parser_version(), page_errors=errors,
    )
    doc.total_chars = sum(len(p.text) for p in pages)
    doc.stats = {"running_header_keys": len(header_keys)}
    return doc


# --------------------------------------------------------------------------- Markdown, HTML, text


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    if b"\x00" in raw:
        raise ParseError("invalid_format")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ParseError("invalid_encoding") from None


def parse_markdown_text(text: str, source_id: str) -> ParsedDocument:
    builder = _SectionBuilder()
    body: list[str] = []
    in_fence = False
    for line in clean_text(text).split("\n") + [""]:
        if line.startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else _MD_HEADING.match(line)
        if match is None and line.strip():
            body.append(line)
            continue
        if body:
            builder.paragraph(None, "\n".join(body))
            body = []
        if match is not None:
            builder.heading(len(match.group(1)), match.group(2))
    return _textual_doc(source_id, "markdown", builder.finish(), text)


class _HTMLBlocks(html.parser.HTMLParser):
    BLOCK_TAGS = {"p", "div", "li", "ul", "ol", "br", "tr", "table", "section", "article", "header", "footer",
                  "nav", "main", "aside", "blockquote", "pre", "dd", "dt", "h5", "h6", "td", "th"}
    HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
    SKIP = {"script", "style", "noscript", "template", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, int, str]] = []  # (kind, level, text)
        self._buf: list[str] = []
        self._skip = 0
        self._heading: int | None = None

    def _flush(self) -> None:
        text = collapse("".join(self._buf))
        self._buf = []
        if text:
            if self._heading is not None:
                self.blocks.append(("heading", self._heading, text))
            else:
                self.blocks.append(("text", 0, text))

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.HEADINGS:
            self._flush()
            self._heading = self.HEADINGS[tag]
        elif tag in self.BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in self.HEADINGS:
            self._flush()
            self._heading = None
        elif tag in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def parse_html_text(text: str, source_id: str) -> ParsedDocument:
    parser = _HTMLBlocks()
    parser.feed(unicodedata.normalize("NFC", text))
    parser.close()
    builder = _SectionBuilder()
    for kind, level, value in parser.blocks:
        if kind == "heading":
            builder.heading(level, value)
        else:
            builder.paragraph(None, value)
    return _textual_doc(source_id, "html", builder.finish(), " ".join(b[2] for b in parser.blocks))


def parse_plain_text(text: str, source_id: str) -> ParsedDocument:
    builder = _SectionBuilder()
    for block in _paragraph_blocks(clean_text(text)):
        builder.paragraph(None, block)
    return _textual_doc(source_id, "text", builder.finish(), text)


def _textual_doc(source_id: str, kind: str, sections: list[Section], raw: str) -> ParsedDocument:
    page = collapse(clean_text(raw))
    doc = ParsedDocument(
        source_id=source_id, kind=kind, sections=sections, pages=[PageText(None, page)], total_pages=None,
        pages_parsed=None, page_limit=None, parser_version=parser_version(),
    )
    doc.total_chars = len(page)
    return doc


# --------------------------------------------------------------------------- entry point


def parser_version() -> str:
    try:
        return f"{PARSER_VERSION}-pypdf{_pypdf_version()}"
    except ImportError:  # pragma: no cover - environment problem
        return f"{PARSER_VERSION}-nopypdf"


def parse_document(path: Path, source_id: str, *, page_limit: int | None = None,
                   min_chars_per_page: int | None = None) -> ParsedDocument:
    """Parse one document file. Raises ParseError with a stable code on failure.

    `page_limit` restricts PDF extraction to the first N pages (the total is
    still recorded). When `min_chars_per_page` is given and the average
    extracted characters per parsed page is below it, raises
    `ParseError("no_extractable_text")` with the page and character counts.
    """
    if not path.is_file():
        raise ParseError("file_missing")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        doc = parse_pdf(path, source_id, page_limit=page_limit)
    elif suffix in MARKDOWN_SUFFIXES:
        doc = parse_markdown_text(_read_text(path), source_id)
    elif suffix in HTML_SUFFIXES:
        doc = parse_html_text(_read_text(path), source_id)
    elif suffix in TEXT_SUFFIXES:
        doc = parse_plain_text(_read_text(path), source_id)
    else:
        raise ParseError("unsupported_format", suffix=suffix)
    if min_chars_per_page is not None and doc.avg_chars_per_page < min_chars_per_page:
        raise ParseError(
            "no_extractable_text", page_count=doc.pages_parsed, total_pages=doc.total_pages,
            extracted_chars=doc.total_chars, avg_chars_per_page=round(doc.avg_chars_per_page, 1),
        )
    if not any(s.paragraphs for s in doc.sections):
        raise ParseError("no_extractable_text", page_count=doc.pages_parsed, extracted_chars=doc.total_chars)
    return doc


def iter_paragraph_text(sections: Iterable[Section]) -> Iterator[str]:
    for section in sections:
        for paragraph in section.paragraphs:
            yield paragraph.text
