"""Sources loader, parsers, token counter and chunker examples (Spec 06, Requirements 2 and 3)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pypdf")
from pypdf import PdfWriter  # noqa: E402
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject  # noqa: E402

from app.knowledge import tokenizer as tok  # noqa: E402
from app.knowledge.chunking import CHUNKER_VERSION, chunk_sections, make_chunk_id  # noqa: E402
from app.knowledge.parsing import (  # noqa: E402
    Paragraph,
    ParseError,
    Section,
    clean_text,
    heading_level,
    parse_document,
    parse_html_text,
    parse_markdown_text,
)
from app.knowledge.sources import (  # noqa: E402
    Source,
    SourcesError,
    load_sources,
    parse_page_limits,
    parse_sources,
    source_file,
)

BODY = (
    "Leakage from distribution mains is detected by regular inspection of valves and joints. "
    "Repair crews isolate the affected section before excavation and restore the road surface afterwards. "
)


def _pdf(path: Path, pages: list[list[str]]) -> Path:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for lines in pages:
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        ops = ["BT", "/F1 10 Tf", "72 740 Td", "12 TL"] + [f"({line}) Tj T*" for line in lines] + ["ET"]
        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("latin-1"))
        page.replace_contents(stream)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _body_lines(n: int = 3) -> list[str]:
    text = BODY * n
    return [text[i : i + 80].strip() for i in range(0, len(text), 80)]


# --------------------------------------------------------------------------- sources


def test_load_real_sources_catalog():
    sources = load_sources()
    assert len(sources) == 12
    assert len({s.id for s in sources}) == 12
    cpheeo = next(s for s in sources if s.id == "cpheeo-2005-om-water-supply")
    assert cpheeo.domain == "water_supply" and cpheeo.url and cpheeo.title


def test_parse_sources_reports_every_problem():
    catalog = {"sources": [
        {"id": "a", "title": "A", "local_path": "knowledge/documents/roads/a.pdf", "domain": "roads"},
        {"id": "a", "title": "A2", "local_path": "knowledge/documents/roads/b.pdf", "domain": "roads"},
        {"id": "c", "title": "C", "local_path": "knowledge/documents/x/c.pdf", "domain": "space"},
        {"id": "d", "title": "", "local_path": "../d.pdf", "domain": "roads"},
        {"id": "e", "title": "E", "local_path": "../../etc/e.pdf", "domain": "roads"},
    ]}
    with pytest.raises(SourcesError) as err:
        parse_sources(catalog)
    text = " | ".join(err.value.problems)
    assert "a: duplicate id" in text
    assert "unknown domain" in text
    assert "d: missing title" in text
    assert "e: local_path must be relative" in text


def test_missing_optional_metadata_stays_null():
    (source,) = parse_sources({"sources": [
        {"id": "x", "title": "X", "local_path": "knowledge/documents/roads/x.md", "domain": "roads",
         "publisher": "", "publication_year": "2010"},
    ]})
    assert source.publisher is None and source.year is None and source.url is None
    assert source.redistributable is None


def test_source_file_stays_inside_knowledge_dir(tmp_path: Path):
    base = tmp_path / "knowledge"
    base.mkdir()
    ok = Source(id="x", title="X", local_path="knowledge/documents/roads/x.md", domain="roads")
    assert source_file(ok, base) == (base / "documents" / "roads" / "x.md").resolve()
    outside = Source(id="y", title="Y", local_path="other/y.md", domain="roads")
    with pytest.raises(SourcesError):
        source_file(outside, base)


def test_parse_page_limits():
    assert parse_page_limits("") == {}
    assert parse_page_limits("fhwa-nhi-05-037-geotech-pavements:300, a:2") == {
        "fhwa-nhi-05-037-geotech-pavements": 300, "a": 2,
    }
    with pytest.raises(ValueError):
        parse_page_limits("a:0")
    with pytest.raises(ValueError):
        parse_page_limits("nolimit")


# --------------------------------------------------------------------------- headings


@pytest.mark.parametrize(("line", "level"), [
    ("CHAPTER 4", 1),
    ("Chapter 4 Distribution System", 1),
    ("4 Distribution Systems", 1),
    ("4.4 Leak Detection", 2),
    ("4.4.2 Valve Inspection", 3),
    ("MAINTENANCE OF VALVES", 1),
    ("Repair crews isolate the affected section.", None),
    ("the pipe was replaced, then", None),
    ("2005 was a year of floods and many other events in the city", None),
    ("ab", None),
    ("1. Settlement", None),  # list item
    ("4Fe(HCO3)2 +O2 +2H2 O = 4", None),  # formula, not upper-case prose
])
def test_heading_level(line: str, level: int | None):
    assert heading_level(line) == level


def test_clean_text_decodes_hex_glyph_names_and_joins_hyphenation():
    assert clean_text("/G33/G2E/G36/G2E/G31 Earthen Dams") == "3.6.1 Earthen Dams"
    assert clean_text("distri-\nbution  main") == "distribution main"
    assert clean_text("/G1F/G33") == "/G1F/G33"  # non-printable codes stay as extracted


def test_upper_case_heading_nests_below_numbered_heading():
    assert heading_level("MAINTENANCE OF VALVES", previous_numbered_level=2) == 3


# --------------------------------------------------------------------------- PDF


def test_pdf_pages_headings_running_headers_and_page_numbers(tmp_path: Path):
    pages = []
    for n in range(1, 6):
        lines = ["CivicStein Test Manual"]
        if n == 1:
            lines += ["1 Introduction"]
        if n == 3:
            lines += ["1.1 Leak Detection"]
        lines += _body_lines()
        lines += [f"Page {n}"]
        pages.append(lines)
    doc = parse_document(_pdf(tmp_path / "manual.pdf", pages), "test-manual", min_chars_per_page=200)
    assert doc.kind == "pdf" and doc.total_pages == 5 and doc.pages_parsed == 5 and doc.page_limit is None
    assert [p.page_no for p in doc.pages] == [1, 2, 3, 4, 5]
    all_text = " ".join(p.text for s in doc.sections for p in s.paragraphs)
    assert "CivicStein Test Manual" not in all_text  # running header dropped
    assert "Page 3" not in all_text  # bare page number dropped
    assert "Leakage from distribution mains" in all_text
    paths = {s.path for s in doc.sections}
    assert ("1 Introduction",) in paths
    assert ("1 Introduction", "1.1 Leak Detection") in paths
    leak = next(s for s in doc.sections if s.path == ("1 Introduction", "1.1 Leak Detection"))
    assert {p.page_no for p in leak.paragraphs} == {3, 4, 5}


def test_pdf_page_limit_records_limit_and_total(tmp_path: Path):
    path = _pdf(tmp_path / "long.pdf", [_body_lines() for _ in range(5)])
    doc = parse_document(path, "long", page_limit=2)
    assert doc.total_pages == 5 and doc.pages_parsed == 2 and doc.page_limit == 2
    assert {p.page_no for s in doc.sections for p in s.paragraphs} <= {1, 2}


def test_blank_pdf_is_no_extractable_text(tmp_path: Path):
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(612, 792)
    path = tmp_path / "blank.pdf"
    with path.open("wb") as fh:
        writer.write(fh)
    with pytest.raises(ParseError) as err:
        parse_document(path, "blank", min_chars_per_page=200)
    assert err.value.code == "no_extractable_text"
    assert err.value.details["page_count"] == 3 and err.value.details["extracted_chars"] == 0


def test_sparse_pdf_below_minimum_is_no_extractable_text(tmp_path: Path):
    path = _pdf(tmp_path / "sparse.pdf", [["Figure 1"], ["Figure 2"]])
    with pytest.raises(ParseError) as err:
        parse_document(path, "sparse", min_chars_per_page=200)
    assert err.value.code == "no_extractable_text"


def test_html_saved_as_pdf_is_invalid(tmp_path: Path):
    path = tmp_path / "fake.pdf"
    path.write_bytes(b"<!DOCTYPE html><html><body>Access denied</body></html>")
    with pytest.raises(ParseError) as err:
        parse_document(path, "fake")
    assert err.value.code == "invalid_format"


def test_missing_file(tmp_path: Path):
    with pytest.raises(ParseError) as err:
        parse_document(tmp_path / "absent.pdf", "absent")
    assert err.value.code == "file_missing"


# --------------------------------------------------------------------------- Markdown and HTML


def test_markdown_headings_give_section_paths(tmp_path: Path):
    md = (
        "# Water Main Breaks\n\nIntro paragraph about breaks.\n\n"
        "## Causes\n\nCold weather and old pipes cause breaks.\nSoil movement too.\n\n"
        "### Ground movement\n\nSettlement stresses joints.\n\n"
        "## Repair\n\nCrews excavate and clamp the pipe.\n"
    )
    path = tmp_path / "page.md"
    path.write_text(md, encoding="utf-8")
    doc = parse_document(path, "md")
    assert doc.kind == "markdown" and doc.total_pages is None
    by_path = {s.path: [p.text for p in s.paragraphs] for s in doc.sections}
    assert by_path[("Water Main Breaks",)] == ["Intro paragraph about breaks."]
    assert by_path[("Water Main Breaks", "Causes")] == ["Cold weather and old pipes cause breaks. Soil movement too."]
    assert ("Water Main Breaks", "Causes", "Ground movement") in by_path
    assert by_path[("Water Main Breaks", "Repair")] == ["Crews excavate and clamp the pipe."]
    assert all(p.page_no is None for s in doc.sections for p in s.paragraphs)


def test_markdown_ignores_hashes_in_code_fences():
    doc = parse_markdown_text("# Title\n\n```\n# not a heading\n```\n", "md")
    assert [s.path for s in doc.sections] == [("Title",)]


def test_html_headings_and_script_removal():
    html = (
        "<html><head><style>p{color:red}</style><script>alert('x')</script></head><body>"
        "<h1>Drainage</h1><p>Drains carry storm water.</p>"
        "<h2>Blockage</h2><p>Silt &amp; debris block inlets.</p><ul><li>Clean before monsoon</li></ul>"
        "</body></html>"
    )
    doc = parse_html_text(html, "html")
    by_path = {s.path: [p.text for p in s.paragraphs] for s in doc.sections}
    assert by_path[("Drainage",)] == ["Drains carry storm water."]
    assert by_path[("Drainage", "Blockage")] == ["Silt & debris block inlets.", "Clean before monsoon"]
    joined = json.dumps(list(by_path.values()))
    assert "alert" not in joined and "color" not in joined


def test_text_file_paragraphs(tmp_path: Path):
    path = tmp_path / "notes.txt"
    path.write_text("First para line one\nline two.\n\nSecond para.\n", encoding="utf-8")
    doc = parse_document(path, "txt")
    assert [p.text for p in doc.sections[0].paragraphs] == ["First para line one line two.", "Second para."]


# --------------------------------------------------------------------------- tokenizer


def _real_counter():
    from app.core.config import get_settings

    settings = get_settings()
    path, _ = tok.find_tokenizer_file(settings.EMBEDDING_MODEL, settings.EMBEDDING_CACHE_DIR)
    if path is None:
        pytest.skip("MiniLM tokenizer.json is not cached locally")
    return tok.HFTokenCounter(path)


def test_real_tokenizer_excludes_cls_and_sep_and_does_not_truncate():
    counter = _real_counter()
    text = "Water main leak near the junction box"
    assert counter.count_with_special_tokens(text) == counter.count(text) + 2
    long_text = "pipe " * 400
    assert counter.count(long_text) == 400  # no truncation at 256
    assert tok.CONTENT_TOKEN_BUDGET == 254


def test_missing_tokenizer_file_raises_clear_error(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(tok, "_cache_dirs", lambda cache_dir: [tmp_path])
    tok.reset_token_counter()
    settings = SimpleNamespace(EMBEDDING_MODEL="sentence-transformers/all-MiniLM-L6-v2", EMBEDDING_CACHE_DIR="")
    try:
        with pytest.raises(tok.TokenizerUnavailable) as err:
            tok.get_token_counter(settings=settings)
        assert str(tmp_path) in str(err.value)
    finally:
        tok.reset_token_counter()


def test_unknown_embedding_model_has_no_tokenizer():
    with pytest.raises(tok.TokenizerUnavailable):
        tok.find_tokenizer_file("someone/other-model", None)


# --------------------------------------------------------------------------- chunker examples


def test_chunks_overlap_within_section_and_not_across():
    counter = tok.WhitespacePunctCounter()
    sentences = [f"Sentence number {i} describes the valve chamber." for i in range(60)]
    sections = [
        Section(("A",), (Paragraph(1, " ".join(sentences[:40])), Paragraph(2, " ".join(sentences[40:])))),
        Section(("B",), (Paragraph(3, "Short closing section."),)),
    ]
    chunks = chunk_sections("src", sections, counter, target=60, overlap=20, max_tokens=80)
    a = [c for c in chunks if c.section_path == "A"]
    b = [c for c in chunks if c.section_path == "B"]
    assert len(a) > 2 and len(b) == 1
    for first, second in zip(a, a[1:]):
        last_sentence = first.text.split(". ")[-1]
        assert last_sentence.rstrip(".") in second.text  # trailing sentence repeated as overlap
    assert b[0].text == "Short closing section." and b[0].page_start == b[0].page_end == 3
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert all(c.chunker_version == CHUNKER_VERSION for c in chunks)
    assert a[0].page_start == 1 and a[-1].page_end == 2


def test_overlong_word_is_split_at_token_boundaries_without_loss():
    counter = tok.WhitespacePunctCounter()
    word = "x" * 2000  # 500 approximate tokens
    chunks = chunk_sections("src", [Section((), (Paragraph(None, f"before {word} after"),))], counter,
                            target=200, overlap=35, max_tokens=254)
    assert all(1 <= c.token_count <= 254 for c in chunks)
    assert "".join(c.text for c in chunks).replace(" ", "").count("x") >= 2000
    assert chunks[0].section_path is None and chunks[0].page_start is None


def test_chunk_id_formula():
    cid = make_chunk_id("src", 3, 4, 5, "ab" * 32)
    assert cid.startswith("kc_") and len(cid) == 35
    assert cid == make_chunk_id("src", 3, 4, 5, "ab" * 32)
    assert cid != make_chunk_id("src", 4, 4, 5, "ab" * 32)


def test_invalid_chunk_parameters():
    counter = tok.WhitespacePunctCounter()
    with pytest.raises(ValueError):
        chunk_sections("s", [], counter, target=300, max_tokens=254)
    with pytest.raises(ValueError):
        chunk_sections("s", [], counter, target=50, overlap=50, max_tokens=254)
    with pytest.raises(ValueError):
        chunk_sections("s", [], counter, target=200, overlap=10, max_tokens=300)
