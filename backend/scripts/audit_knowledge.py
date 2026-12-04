"""Audit the collected engineering documents against knowledge/sources.json (Spec 06, Requirement 1).

Usage (from backend/):
    python scripts/audit_knowledge.py [--knowledge-dir PATH] [--out-dir PATH] [--min-chars-per-page N]

The auditor trusts nothing recorded in sources.json. For every Source it opens the
file, recomputes SHA256 and byte size, checks magic bytes, extracts text (pypdf per
page for PDF, stdlib for Markdown/HTML/text) and measures page and character counts.
It cross-checks unlisted files, missing metadata, duplicate files (identical SHA256)
and near-duplicate text (Jaccard of hashed 5-word shingles >= 0.9). Claims in
sources.json (page counts, chapter/page references, publication years) are reported,
never corrected.

Outputs: <out-dir>/audit_report.json, AUDIT.md, ACQUISITION.md. Documents and
sources.json are opened read-only and never modified.

Exit code 1 if any Source is missing, checksum_mismatch, invalid or
no_extractable_text; otherwise 0. No settings, database or network are used.
"""

from __future__ import annotations

import argparse
import hashlib
import html.parser
import json
import logging
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUDITOR_VERSION = "a1"
DEFAULT_MIN_CHARS_PER_PAGE = 200
LOW_TEXT_PAGE_CHARS = 50
SHINGLE_SIZE = 5
NEAR_DUPLICATE_JACCARD = 0.9
MAX_LISTED_PAGES = 60

REQUIRED_FIELDS = (
    "id",
    "title",
    "publisher",
    "source_url",
    "local_path",
    "domain",
    "sha256",
    "file_size_bytes",
    "licensing_and_redistribution",
    "github_redistributable",
)

# Statuses that make the audit fail (exit code 1).
BLOCKING_STATUSES = ("missing", "checksum_mismatch", "invalid", "no_extractable_text")
# Order used to pick a single primary status when several issues are present.
STATUS_SEVERITY = (
    "missing",
    "invalid",
    "empty",
    "no_extractable_text",
    "checksum_mismatch",
    "size_mismatch",
    "ok",
)

TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".html", ".htm"}
IGNORED_FILENAMES = {".gitkeep", ".DS_Store", "Thumbs.db"}

_TOTAL_PAGES_RE = re.compile(r"Total\s+(\d[\d,]*)\s+PDF\s+pages", re.IGNORECASE)
_COMPLETE_PAGES_RE = re.compile(r"Pages\s+1\s*-\s*(\d+)\s*\(", re.IGNORECASE)
_PDF_DATE_YEAR_RE = re.compile(r"^(?:D:)?(\d{4})")
_WS_RE = re.compile(r"\s+")
_WORD_RE = re.compile(r"\w+", re.UNICODE)

logging.getLogger("pypdf").setLevel(logging.ERROR)


# --------------------------------------------------------------------------- helpers


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _clean(text: str) -> str:
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()


def shingles(text: str, size: int = SHINGLE_SIZE) -> set[int]:
    """Hashed word shingles of lower-cased text (8-byte blake2b per shingle)."""
    words = [w.lower() for w in _WORD_RE.findall(text)]
    if len(words) < size:
        return {_h(" ".join(words))} if words else set()
    return {_h(" ".join(words[i : i + size])) for i in range(len(words) - size + 1)}


def _h(value: str) -> int:
    return int.from_bytes(hashlib.blake2b(value.encode("utf-8"), digest_size=8).digest(), "big")


def jaccard(a: set[int], b: set[int]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class _HTMLText(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _looks_like_html(head: bytes) -> bool:
    sample = head[:4096].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return sample.startswith(b"<") and (b"<html" in sample or b"<!doctype html" in sample or b"<head" in sample)


# --------------------------------------------------------------------------- extraction


@dataclass
class Extraction:
    kind: str  # pdf | markdown | html | text | unknown
    parser: str
    ok: bool = True
    error: str | None = None
    page_count: int | None = None
    page_chars: list[int] = field(default_factory=list)
    page_errors: int = 0
    total_chars: int = 0
    text: str = ""
    pdf_metadata: dict[str, str] = field(default_factory=dict)
    encrypted: bool = False
    header_offset: int | None = None
    html_content: bool = False


def _pypdf_version() -> str:
    try:
        import pypdf

        return f"pypdf=={pypdf.__version__}"
    except ImportError:  # pragma: no cover - environment problem, reported in output
        return "pypdf (not installed)"


def extract_pdf(path: Path) -> Extraction:
    result = Extraction(kind="pdf", parser=_pypdf_version())
    with path.open("rb") as fh:
        head = fh.read(4096)
    offset = head[:1024].find(b"%PDF-")
    result.header_offset = offset if offset >= 0 else None
    if offset < 0:
        result.ok = False
        result.html_content = _looks_like_html(head)
        result.error = "html_content_in_pdf" if result.html_content else "missing_pdf_header"
        return result
    try:
        from pypdf import PdfReader
    except ImportError:
        result.ok = False
        result.error = "pypdf_not_installed"
        return result
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            result.encrypted = True
            reader.decrypt("")
        meta = reader.metadata or {}
        for key in ("/Title", "/Author", "/Producer", "/Creator", "/CreationDate", "/ModDate"):
            value = meta.get(key) if hasattr(meta, "get") else None
            if value:
                result.pdf_metadata[key.lstrip("/")] = _clean(str(value))[:200]
        result.page_count = len(reader.pages)
        texts: list[str] = []
        for page in reader.pages:
            try:
                page_text = _clean(page.extract_text() or "")
            except Exception:  # noqa: BLE001 - one bad page must not stop the audit
                result.page_errors += 1
                page_text = ""
            result.page_chars.append(len(page_text))
            texts.append(page_text)
        result.text = "\n".join(texts)
        result.total_chars = sum(result.page_chars)
    except Exception as exc:  # noqa: BLE001 - any parse failure is an audit finding
        result.ok = False
        result.error = f"parse_failed: {type(exc).__name__}: {str(exc)[:160]}"
    return result


def extract_textual(path: Path) -> Extraction:
    suffix = path.suffix.lower()
    kind = "markdown" if suffix in (".md", ".markdown") else "html" if suffix in (".html", ".htm") else "text"
    result = Extraction(kind=kind, parser="stdlib")
    raw = path.read_bytes()
    if b"\x00" in raw:
        result.ok = False
        result.error = "binary_content_in_text_file"
        return result
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        result.ok = False
        result.error = f"not_utf8: {exc.reason}"
        return result
    result.html_content = kind != "html" and _looks_like_html(raw)
    if kind == "html" or result.html_content:
        parser = _HTMLText()
        parser.feed(decoded)
        decoded = " ".join(parser.parts)
    result.text = _clean(decoded)
    result.total_chars = len(result.text)
    return result


def extract(path: Path) -> Extraction:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix in TEXT_SUFFIXES:
        return extract_textual(path)
    return Extraction(kind="unknown", parser="none", ok=False, error=f"unsupported_extension: {suffix}")


# --------------------------------------------------------------------------- claims


def claimed_page_count(chapters: Any) -> tuple[int | None, str | None]:
    if not isinstance(chapters, str):
        return None, None
    for regex in (_TOTAL_PAGES_RE, _COMPLETE_PAGES_RE):
        m = regex.search(chapters)
        if m:
            return int(m.group(1).replace(",", "")), m.group(0)
    return None, None


def pdf_metadata_year(meta: dict[str, str]) -> int | None:
    for key in ("CreationDate", "ModDate"):
        m = _PDF_DATE_YEAR_RE.match(meta.get(key, ""))
        if m:
            return int(m.group(1))
    return None


# --------------------------------------------------------------------------- audit


def _missing_fields(source: dict[str, Any]) -> list[str]:
    missing = []
    for name in REQUIRED_FIELDS:
        value = source.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(name)
    return missing


def _resolve(repo_root: Path, local_path: str) -> Path:
    return (repo_root / local_path).resolve()


def audit_source(source: dict[str, Any], repo_root: Path, min_chars: int) -> tuple[dict[str, Any], Extraction | None]:
    statuses: list[str] = []
    issues: list[str] = []
    entry: dict[str, Any] = {
        "id": source.get("id"),
        "title": source.get("title"),
        "publisher": source.get("publisher"),
        "domain": source.get("domain"),
        "source_url": source.get("source_url"),
        "local_path": source.get("local_path"),
        "recorded": {
            "sha256": source.get("sha256"),
            "file_size_bytes": source.get("file_size_bytes"),
            "publication_year": source.get("publication_year"),
            "verification_status": source.get("verification_status"),
        },
        "licensing_and_redistribution": source.get("licensing_and_redistribution"),
        "github_redistributable": source.get("github_redistributable"),
        "relevant_chapters_and_pages": {
            "text": source.get("relevant_chapters_and_pages"),
            "verified": False,
        },
        "missing_metadata_fields": _missing_fields(source),
    }
    if entry["missing_metadata_fields"]:
        issues.append("missing metadata: " + ", ".join(entry["missing_metadata_fields"]))

    local_path = source.get("local_path")
    path = _resolve(repo_root, local_path) if isinstance(local_path, str) and local_path else None
    if path is None or not path.is_file():
        statuses.append("missing")
        issues.append(f"file not found at {local_path!r}")
        entry.update(measured=None, extraction=None, statuses=statuses, issues=issues, status="missing")
        return entry, None

    domain = source.get("domain")
    if domain and path.parent.name != domain:
        issues.append(f"file directory {path.parent.name!r} differs from domain {domain!r} (informational)")

    size = path.stat().st_size
    sha = file_sha256(path)
    entry["measured"] = {"sha256": sha, "file_size_bytes": size}
    if source.get("sha256") and source["sha256"].lower() != sha:
        statuses.append("checksum_mismatch")
        issues.append(f"sha256 recorded {source['sha256']} but measured {sha}")
    if isinstance(source.get("file_size_bytes"), int) and source["file_size_bytes"] != size:
        statuses.append("size_mismatch")
        issues.append(f"file_size_bytes recorded {source['file_size_bytes']} but measured {size}")

    ext: Extraction | None = None
    if size == 0:
        statuses.append("empty")
        issues.append("file is 0 bytes")
    else:
        ext = extract(path)
        if not ext.ok:
            statuses.append("invalid")
            issues.append(f"cannot parse as {ext.kind}: {ext.error}")
        elif ext.kind == "pdf" and not ext.page_count:
            statuses.append("empty")
            issues.append("PDF has 0 pages")
        elif ext.kind != "pdf" and ext.total_chars == 0:
            statuses.append("empty")
            issues.append("no text content")
        else:
            pages = ext.page_count or 1
            avg = ext.total_chars / pages
            if avg < min_chars:
                statuses.append("no_extractable_text")
                issues.append(
                    f"average {avg:.1f} extracted characters per page is below the minimum {min_chars} "
                    f"({ext.total_chars} characters over {pages} page(s))"
                )
        if ext.html_content and ext.kind != "pdf":
            issues.append("text file contains an HTML document")
        if ext.header_offset not in (None, 0):
            issues.append(f"%PDF- header found at byte offset {ext.header_offset}, not 0")
        if ext.page_errors:
            issues.append(f"{ext.page_errors} page(s) raised errors during text extraction")

    if ext is not None:
        low_pages = [i + 1 for i, c in enumerate(ext.page_chars) if c < LOW_TEXT_PAGE_CHARS]
        pages = ext.page_count
        entry["extraction"] = {
            "kind": ext.kind,
            "parser": ext.parser,
            "parse_ok": ext.ok,
            "error": ext.error,
            "page_count": pages,
            "total_chars": ext.total_chars,
            "avg_chars_per_page": round(ext.total_chars / pages, 1) if pages else None,
            "pages_under_50_chars": len(low_pages) if ext.kind == "pdf" else None,
            "pages_under_50_chars_list": low_pages[:MAX_LISTED_PAGES] if ext.kind == "pdf" else None,
            "pages_under_50_chars_list_truncated": len(low_pages) > MAX_LISTED_PAGES,
            "page_errors": ext.page_errors,
            "encrypted": ext.encrypted,
            "pdf_metadata": ext.pdf_metadata or None,
        }
        if low_pages and ext.kind == "pdf" and ext.ok:
            issues.append(
                f"{len(low_pages)} of {pages} page(s) have fewer than {LOW_TEXT_PAGE_CHARS} extracted characters "
                "(image-only, blank or figure pages)"
            )
    else:
        entry["extraction"] = None

    claimed, claim_text = claimed_page_count(source.get("relevant_chapters_and_pages"))
    actual_pages = ext.page_count if ext is not None else None
    entry["page_count_claim"] = {
        "claimed": claimed,
        "claim_text": claim_text,
        "actual": actual_pages,
        "matches": (claimed == actual_pages) if claimed is not None and actual_pages is not None else None,
    }
    if claimed is not None and actual_pages is not None and claimed != actual_pages:
        issues.append(f"claimed {claimed} pages ({claim_text!r}) but the PDF has {actual_pages}")

    meta_year = pdf_metadata_year(ext.pdf_metadata) if ext is not None else None
    recorded_year = source.get("publication_year")
    entry["year_check"] = {
        "recorded_publication_year": recorded_year,
        "pdf_metadata_year": meta_year,
        "note": "PDF CreationDate/ModDate is the file production date, not necessarily the publication year",
    }
    if meta_year is not None and isinstance(recorded_year, int) and meta_year != recorded_year:
        issues.append(
            f"recorded publication_year {recorded_year} differs from PDF metadata year {meta_year} (informational)"
        )

    if not statuses:
        statuses.append("ok")
    entry["statuses"] = statuses
    entry["issues"] = issues
    entry["status"] = min(statuses, key=STATUS_SEVERITY.index)
    return entry, ext


def list_document_files(documents_dir: Path) -> list[Path]:
    if not documents_dir.is_dir():
        return []
    return sorted(
        p.resolve() for p in documents_dir.rglob("*") if p.is_file() and p.name not in IGNORED_FILENAMES
    )


def run_audit(knowledge_dir: Path, min_chars: int = DEFAULT_MIN_CHARS_PER_PAGE) -> dict[str, Any]:
    knowledge_dir = knowledge_dir.resolve()
    repo_root = knowledge_dir.parent
    sources_path = knowledge_dir / "sources.json"
    catalog = json.loads(sources_path.read_text(encoding="utf-8"))
    sources = catalog.get("sources", [])
    metadata = catalog.get("metadata", {})

    entries: list[dict[str, Any]] = []
    extractions: dict[str, Extraction] = {}
    for source in sources:
        entry, ext = audit_source(source, repo_root, min_chars)
        entries.append(entry)
        if ext is not None and ext.ok and ext.text:
            extractions[str(entry["id"])] = ext

    # Duplicate source ids.
    id_counts: dict[str, int] = {}
    for s in sources:
        id_counts[str(s.get("id"))] = id_counts.get(str(s.get("id")), 0) + 1
    duplicate_ids = sorted(i for i, n in id_counts.items() if n > 1)

    # Unlisted files and SHA256 duplicates across every file under documents/.
    listed = {
        _resolve(repo_root, s["local_path"]) for s in sources if isinstance(s.get("local_path"), str) and s["local_path"]
    }
    documents_dir = knowledge_dir / "documents"
    files = list_document_files(documents_dir)
    unlisted = [p for p in files if p not in listed]
    by_hash: dict[str, list[str]] = {}
    for p in files:
        by_hash.setdefault(file_sha256(p), []).append(p.relative_to(repo_root).as_posix())
    hash_duplicates = [{"sha256": h, "files": sorted(v)} for h, v in sorted(by_hash.items()) if len(v) > 1]

    # Near-duplicate extracted text between listed sources.
    shingle_sets = {sid: shingles(ext.text) for sid, ext in extractions.items()}
    ids = sorted(shingle_sets)
    near_duplicates = []
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            score = jaccard(shingle_sets[a], shingle_sets[b])
            if score >= NEAR_DUPLICATE_JACCARD:
                near_duplicates.append({"source_ids": [a, b], "jaccard": round(score, 4)})

    for entry in entries:
        sid = entry["id"]
        for dup in hash_duplicates:
            if entry.get("local_path") in dup["files"]:
                entry["issues"].append("identical SHA256 to: " + ", ".join(f for f in dup["files"] if f != entry["local_path"]))
        for nd in near_duplicates:
            if sid in nd["source_ids"]:
                other = [x for x in nd["source_ids"] if x != sid][0]
                entry["issues"].append(f"near-duplicate text of {other} (Jaccard {nd['jaccard']})")

    status_counts: dict[str, int] = {}
    for entry in entries:
        status_counts[entry["status"]] = status_counts.get(entry["status"], 0) + 1
    blocking = [e["id"] for e in entries if set(e["statuses"]) & set(BLOCKING_STATUSES)]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "auditor_version": AUDITOR_VERSION,
        "parser_versions": {"pdf": _pypdf_version(), "markdown_html_text": f"python-stdlib {sys.version.split()[0]}"},
        "settings": {
            "min_chars_per_page": min_chars,
            "low_text_page_chars": LOW_TEXT_PAGE_CHARS,
            "shingle_size": SHINGLE_SIZE,
            "near_duplicate_jaccard": NEAR_DUPLICATE_JACCARD,
        },
        "sources_json": {
            "path": sources_path.relative_to(repo_root).as_posix(),
            "sha256": file_sha256(sources_path),
            "metadata_total_sources": metadata.get("total_sources"),
            "actual_source_entries": len(sources),
            "metadata_generated_at": metadata.get("generated_at"),
        },
        "failed_downloads": metadata.get("failed_downloads", []),
        "summary": {
            "sources": len(entries),
            "status_counts": dict(sorted(status_counts.items())),
            "blocking_source_ids": blocking,
            "unlisted_files": len(unlisted),
            "hash_duplicate_groups": len(hash_duplicates),
            "near_duplicate_pairs": len(near_duplicates),
            "duplicate_source_ids": duplicate_ids,
            "redistributable_source_ids": [e["id"] for e in entries if e.get("github_redistributable") is True],
        },
        "cross_checks": {
            "unlisted_files": [p.relative_to(repo_root).as_posix() for p in unlisted],
            "hash_duplicates": hash_duplicates,
            "near_duplicates": near_duplicates,
            "duplicate_source_ids": duplicate_ids,
        },
        "sources": entries,
    }


# --------------------------------------------------------------------------- reports


def _fmt_size(n: Any) -> str:
    return f"{n:,}" if isinstance(n, int) else "n/a"


def _md_escape(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def render_audit_md(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Knowledge Audit",
        "",
        f"Generated {report['generated_at']} by `backend/scripts/audit_knowledge.py` "
        f"(auditor {report['auditor_version']}, {report['parser_versions']['pdf']}). "
        "Machine-readable results: [audit_report.json](audit_report.json).",
        "",
        "Every value under *measured* was computed from the local file during this run. Values under *recorded* "
        "and *claimed* come from `sources.json` and were not corrected. The `relevant_chapters_and_pages` text "
        "of every Source is **unverified**. PDF metadata dates describe file production, not publication.",
        "",
        "## Summary",
        "",
        f"- Sources listed: {s['sources']} (metadata `total_sources`: {report['sources_json']['metadata_total_sources']})",
        f"- Status counts: " + ", ".join(f"`{k}` {v}" for k, v in s["status_counts"].items()),
        f"- Blocking Sources (missing, checksum_mismatch, invalid, no_extractable_text): "
        + (", ".join(f"`{i}`" for i in s["blocking_source_ids"]) or "none"),
        f"- Unlisted files under `documents/`: {s['unlisted_files']}",
        f"- Identical-SHA256 groups: {s['hash_duplicate_groups']}; near-duplicate text pairs "
        f"(Jaccard >= {report['settings']['near_duplicate_jaccard']}): {s['near_duplicate_pairs']}",
        f"- Duplicate Source ids: {', '.join(s['duplicate_source_ids']) or 'none'}",
        f"- `github_redistributable: true` (as recorded): " + (", ".join(f"`{i}`" for i in s["redistributable_source_ids"]) or "none"),
        "",
        "## Sources",
        "",
        "| Source | Status | Size match | SHA256 match | Pages (claimed / actual) | Avg chars/page | Pages < 50 chars | Year (recorded / PDF meta) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for e in report["sources"]:
        m = e.get("measured") or {}
        r = e["recorded"]
        x = e.get("extraction") or {}
        pc = e.get("page_count_claim") or {}
        yc = e.get("year_check") or {}
        size_ok = "n/a" if not m else ("yes" if m.get("file_size_bytes") == r.get("file_size_bytes") else "**no**")
        sha_ok = "n/a" if not m else ("yes" if (r.get("sha256") or "").lower() == m.get("sha256") else "**no**")
        claimed = pc.get("claimed") if pc.get("claimed") is not None else "-"
        actual = x.get("page_count") if x.get("page_count") is not None else "-"
        lines.append(
            f"| `{_md_escape(e['id'])}` | {', '.join(e['statuses'])} | {size_ok} | {sha_ok} | {claimed} / {actual} | "
            f"{_md_escape(x.get('avg_chars_per_page') if x.get('avg_chars_per_page') is not None else '-')} | {_md_escape(x.get('pages_under_50_chars') if x.get('pages_under_50_chars') is not None else '-')} | "
            f"{_md_escape(yc.get('recorded_publication_year'))} / {_md_escape(yc.get('pdf_metadata_year') or '-')} |"
        )
    lines += ["", "## Findings per Source", ""]
    for e in report["sources"]:
        lines.append(f"### `{e['id']}`")
        lines.append("")
        lines.append(f"- Title (recorded): {e.get('title')}")
        lines.append(f"- File: `{e.get('local_path')}`")
        x = e.get("extraction") or {}
        if x.get("pdf_metadata"):
            meta = "; ".join(f"{k}: {v}" for k, v in x["pdf_metadata"].items())
            lines.append(f"- PDF metadata (informational): {meta}")
        if x.get("pages_under_50_chars_list"):
            more = " (list truncated)" if x.get("pages_under_50_chars_list_truncated") else ""
            lines.append(f"- Pages under 50 extracted characters: {x['pages_under_50_chars_list']}{more}")
        lines.append(f"- Licensing (recorded): {e.get('licensing_and_redistribution')}")
        lines.append(f"- `github_redistributable` (recorded): {e.get('github_redistributable')}")
        lines.append(f"- Chapters/pages claim (unverified): {e['relevant_chapters_and_pages']['text']}")
        if e["issues"]:
            lines.append("- Issues:")
            lines += [f"  - {_md_escape(i)}" for i in e["issues"]]
        else:
            lines.append("- Issues: none")
        lines.append("")
    cc = report["cross_checks"]
    lines += ["## Cross-checks", ""]
    lines.append("- Unlisted files: " + (", ".join(f"`{p}`" for p in cc["unlisted_files"]) or "none"))
    lines.append(
        "- Identical SHA256: "
        + ("; ".join(", ".join(f"`{f}`" for f in d["files"]) for d in cc["hash_duplicates"]) or "none")
    )
    lines.append(
        "- Near-duplicate text: "
        + ("; ".join(f"{a} / {b} ({d['jaccard']})" for d in cc["near_duplicates"] for a, b in [d["source_ids"]]) or "none")
    )
    lines += ["", "## Failed downloads (as recorded in sources.json)", ""]
    if report["failed_downloads"]:
        for fd in report["failed_downloads"]:
            lines.append(f"- **{fd.get('requested_source')}**: {fd.get('reason')}")
            for url in fd.get("attempted_urls", []):
                lines.append(f"  - attempted: {url}")
    else:
        lines.append("- none recorded")
    lines.append("")
    return "\n".join(lines)


def render_acquisition_md(report: dict[str, Any]) -> str:
    lines = [
        "# Knowledge Source Acquisition",
        "",
        "Document binaries under `knowledge/documents/` are not committed (see `.gitignore`): most Sources are not "
        "cleared for redistribution. This file lists where each Source was obtained and the checksums to verify a "
        f"local copy. Measured values come from the audit run of {report['generated_at']}.",
        "",
        "## Steps",
        "",
        "1. Download each `source_url` below to its `local_path` (relative to the repository root), for example:",
        "   - PowerShell: `Invoke-WebRequest -Uri <source_url> -OutFile <local_path>`",
        "   - POSIX: `curl -L -o <local_path> <source_url>`",
        "2. Verify the checksum: `Get-FileHash -Algorithm SHA256 <local_path>` (PowerShell) or `sha256sum <local_path>`.",
        "   The value must equal the measured SHA256 below. A different value means the publisher changed the file "
        "or the download returned an error page; do not edit `sources.json` to match.",
        "3. Run `python scripts/audit_knowledge.py` from `backend/` and review `knowledge/AUDIT.md`.",
        "",
        "Web pages saved as Markdown (for example the Portland Water Bureau page) were converted by hand from HTML. "
        "A fresh download returns HTML whose checksum will not match; the recorded checksum identifies the "
        "converted file used here. Publisher sites can change or remove files; URLs were not re-checked by the audit.",
        "",
        "## Sources",
        "",
    ]
    for e in report["sources"]:
        m = e.get("measured") or {}
        r = e["recorded"]
        lines += [
            f"### `{e['id']}`",
            "",
            f"- Title: {e.get('title')}",
            f"- Publisher: {e.get('publisher')}",
            f"- URL: {e.get('source_url')}",
            f"- Local path: `{e.get('local_path')}`",
            f"- Size (recorded / measured): {_fmt_size(r.get('file_size_bytes'))} / {_fmt_size(m.get('file_size_bytes'))} bytes",
            f"- SHA256 (recorded): `{r.get('sha256')}`",
            f"- SHA256 (measured): `{m.get('sha256') or 'file missing'}`",
            f"- Audit status: {', '.join(e['statuses'])}",
            f"- Licensing (recorded): {e.get('licensing_and_redistribution')}",
            f"- `github_redistributable` (recorded): {e.get('github_redistributable')}",
            "",
        ]
    lines += ["## Sources that could not be obtained", ""]
    for fd in report["failed_downloads"]:
        lines.append(f"- {fd.get('requested_source')}: {fd.get('reason')}")
    if not report["failed_downloads"]:
        lines.append("- none recorded")
    lines.append("")
    return "\n".join(lines)


def write_outputs(report: dict[str, Any], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / "audit_report.json", out_dir / "AUDIT.md", out_dir / "ACQUISITION.md"]
    paths[0].write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    paths[1].write_text(render_audit_md(report), encoding="utf-8")
    paths[2].write_text(render_acquisition_md(report), encoding="utf-8")
    return paths


def exit_code(report: dict[str, Any]) -> int:
    return 1 if report["summary"]["blocking_source_ids"] else 0


def main(argv: list[str] | None = None) -> int:
    default_dir = Path(__file__).resolve().parents[2] / "knowledge"
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--knowledge-dir", type=Path, default=default_dir)
    parser.add_argument("--out-dir", type=Path, default=None, help="defaults to --knowledge-dir")
    parser.add_argument("--min-chars-per-page", type=int, default=DEFAULT_MIN_CHARS_PER_PAGE)
    args = parser.parse_args(argv)
    report = run_audit(args.knowledge_dir, args.min_chars_per_page)
    written = write_outputs(report, args.out_dir or args.knowledge_dir)
    for e in report["sources"]:
        print(f"{e['status']:<20} {e['id']}  ({len(e['issues'])} issue(s))")
    s = report["summary"]
    print(f"unlisted={s['unlisted_files']} hash_dup_groups={s['hash_duplicate_groups']} near_dup_pairs={s['near_duplicate_pairs']}")
    for p in written:
        print(f"wrote {p}")
    return exit_code(report)


if __name__ == "__main__":
    raise SystemExit(main())
