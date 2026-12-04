"""Knowledge audit script (Spec 06, Requirement 1). Temp directory fixtures; no DB or network."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

pypdf = pytest.importorskip("pypdf")
from pypdf import PdfWriter  # noqa: E402
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject  # noqa: E402

from scripts import audit_knowledge as audit  # noqa: E402

LOREM = (
    "Water mains leak at joints when ground movement and corrosion weaken the pipe wall. "
    "Escaping water softens the subgrade beneath the pavement and can wash fine soil into the pipe trench. "
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _text_pdf(path: Path, pages: list[str]) -> None:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for text in pages:
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        lines = [text[i : i + 80] for i in range(0, len(text), 80)]
        ops = ["BT", "/F1 10 Tf", "72 740 Td", "12 TL"]
        ops += [f"({line}) Tj T*" for line in lines]
        ops.append("ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("latin-1"))
        page.replace_contents(stream)
    with path.open("wb") as fh:
        writer.write(fh)


def _blank_pdf(path: Path, n: int) -> None:
    writer = PdfWriter()
    for _ in range(n):
        writer.add_blank_page(612, 792)
    with path.open("wb") as fh:
        writer.write(fh)


def _source(sid: str, rel: str, path: Path | None, **over) -> dict:
    entry = {
        "id": sid,
        "title": f"Title {sid}",
        "publisher": "Synthetic Publisher",
        "publication_year": 2020,
        "source_url": f"https://example.invalid/{sid}",
        "local_path": rel,
        "domain": "water_supply",
        "relevant_chapters_and_pages": "Chapter 1 (pp. 1-2).",
        "licensing_and_redistribution": "Synthetic test file.",
        "github_redistributable": False,
        "file_size_bytes": path.stat().st_size if path and path.exists() else 123,
        "sha256": _sha(path) if path and path.exists() else "0" * 64,
        "verification_status": "verified_pdf",
    }
    entry.update(over)
    return entry


@pytest.fixture()
def kb(tmp_path: Path) -> Path:
    root = tmp_path / "knowledge"
    docs = root / "documents" / "water_supply"
    docs.mkdir(parents=True)
    good_pdf = docs / "good.pdf"
    _text_pdf(good_pdf, [LOREM * 2, "Pipe repair procedure. " + LOREM * 2])
    good_md = docs / "good.md"
    good_md.write_text("# Main breaks\n\n" + LOREM * 3, encoding="utf-8")
    dup_md = docs / "copy_of_good.md"
    shutil.copyfile(good_md, dup_md)
    bad_sum = docs / "bad_checksum.md"
    bad_sum.write_text("# Other\n\nValve isolation and service restoration notes. " * 10, encoding="utf-8")
    html_pdf = docs / "html.pdf"
    html_pdf.write_text("<!DOCTYPE html><html><head><title>Challenge</title></head><body>WAF</body></html>")
    blank = docs / "blank.pdf"
    _blank_pdf(blank, 3)
    (docs / "unlisted.txt").write_text("not in sources.json", encoding="utf-8")

    rel = "knowledge/documents/water_supply/"
    sources = [
        _source("good-pdf", rel + "good.pdf", good_pdf, relevant_chapters_and_pages="Intro. Total 5 PDF pages."),
        _source("good-md", rel + "good.md", good_md),
        _source("dup-md", rel + "copy_of_good.md", dup_md),
        _source("bad-checksum", rel + "bad_checksum.md", bad_sum, sha256="f" * 64),
        _source("missing-file", rel + "missing.pdf", None),
        _source("html-in-pdf", rel + "html.pdf", html_pdf),
        _source("blank-pdf", rel + "blank.pdf", blank),
        _source("no-publisher", rel + "good.md", good_md, publisher=""),
    ]
    catalog = {"metadata": {"total_sources": 9, "failed_downloads": [{"requested_source": "X", "reason": "timeout"}]},
               "sources": sources}
    (root / "sources.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    return root


def _snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _by_id(report: dict) -> dict[str, dict]:
    return {e["id"]: e for e in report["sources"]}


def test_audit_reports_each_defect(kb: Path):
    report = audit.run_audit(kb, min_chars=200)
    s = _by_id(report)

    assert s["good-pdf"]["status"] == "ok"
    assert s["good-pdf"]["extraction"]["page_count"] == 2
    assert s["good-pdf"]["page_count_claim"] == {
        "claimed": 5, "claim_text": "Total 5 PDF pages", "actual": 2, "matches": False}
    assert any("claimed 5 pages" in i for i in s["good-pdf"]["issues"])
    assert s["good-md"]["status"] == "ok"

    assert s["bad-checksum"]["statuses"] == ["checksum_mismatch"]
    assert s["bad-checksum"]["measured"]["sha256"] == _sha(kb / "documents/water_supply/bad_checksum.md")

    assert s["missing-file"]["status"] == "missing"

    assert s["html-in-pdf"]["status"] == "invalid"
    assert s["html-in-pdf"]["extraction"]["error"] == "html_content_in_pdf"

    blank = s["blank-pdf"]
    assert blank["status"] == "no_extractable_text"
    assert blank["extraction"]["page_count"] == 3
    assert blank["extraction"]["total_chars"] == 0
    assert blank["extraction"]["pages_under_50_chars"] == 3

    assert s["no-publisher"]["missing_metadata_fields"] == ["publisher"]
    for entry in report["sources"]:
        assert entry["relevant_chapters_and_pages"]["verified"] is False
        assert entry["licensing_and_redistribution"] == "Synthetic test file."
        assert entry["github_redistributable"] is False

    cc = report["cross_checks"]
    assert cc["unlisted_files"] == ["knowledge/documents/water_supply/unlisted.txt"]
    dup_files = [set(d["files"]) for d in cc["hash_duplicates"]]
    assert {"knowledge/documents/water_supply/good.md", "knowledge/documents/water_supply/copy_of_good.md"} in dup_files
    assert any(set(d["source_ids"]) == {"dup-md", "good-md"} and d["jaccard"] == 1.0 for d in cc["near_duplicates"])
    assert report["failed_downloads"] == [{"requested_source": "X", "reason": "timeout"}]
    assert report["sources_json"]["metadata_total_sources"] == 9
    assert report["sources_json"]["actual_source_entries"] == 8

    assert set(report["summary"]["blocking_source_ids"]) == {"bad-checksum", "missing-file", "html-in-pdf", "blank-pdf"}
    assert audit.exit_code(report) == 1


def test_main_writes_reports_and_leaves_documents_unchanged(kb: Path, tmp_path: Path):
    before = _snapshot(kb)
    code = audit.main(["--knowledge-dir", str(kb)])
    after = _snapshot(kb)

    assert code == 1
    for name in ("audit_report.json", "AUDIT.md", "ACQUISITION.md"):
        assert (kb / name).is_file()
        after.pop(name)
    assert after == before  # documents and sources.json byte-identical

    report = json.loads((kb / "audit_report.json").read_text(encoding="utf-8"))
    assert report["auditor_version"] == audit.AUDITOR_VERSION
    assert report["parser_versions"]["pdf"].startswith("pypdf==")
    acquisition = (kb / "ACQUISITION.md").read_text(encoding="utf-8")
    assert "https://example.invalid/good-pdf" in acquisition and _sha(kb / "documents/water_supply/good.pdf") in acquisition
    assert "Get-FileHash" in acquisition and "sha256sum" in acquisition
    assert "unverified" in (kb / "AUDIT.md").read_text(encoding="utf-8")


def test_clean_catalog_exits_zero(tmp_path: Path):
    root = tmp_path / "knowledge"
    docs = root / "documents" / "roads"
    docs.mkdir(parents=True)
    md = docs / "a.md"
    md.write_text("# Potholes\n\n" + LOREM * 3, encoding="utf-8")
    src = _source("a", "knowledge/documents/roads/a.md", md, domain="roads")
    (root / "sources.json").write_text(json.dumps({"metadata": {}, "sources": [src]}), encoding="utf-8")
    report = audit.run_audit(root)
    assert report["summary"]["status_counts"] == {"ok": 1}
    assert audit.exit_code(report) == 0


def test_shingle_jaccard_basics():
    a = audit.shingles("one two three four five six seven")
    assert audit.jaccard(a, a) == 1.0
    assert audit.jaccard(a, audit.shingles("completely different words appear in this text")) == 0.0
    assert audit.jaccard(set(), a) == 0.0
