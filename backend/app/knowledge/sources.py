"""Load and validate `knowledge/sources.json` (Spec 06, Requirements 1 and 2.2).

Metadata used for ingestion and citations (title, publisher, URL, year, domain,
licensing, redistribution flag) comes only from this file. Missing optional
values stay None; nothing is inferred from the documents themselves.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DOMAINS = ("water_supply", "roads", "drainage", "streetlights", "electricity", "cross_infrastructure")
REQUIRED_FIELDS = ("id", "title", "local_path", "domain")

# app/knowledge/sources.py -> parents: knowledge pkg, app, backend, repository root.
_REPO_ROOT = Path(__file__).resolve().parents[3]


class SourcesError(ValueError):
    """sources.json is missing, unreadable or invalid. `problems` lists every defect found."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    local_path: str
    domain: str
    publisher: str | None = None
    year: int | None = None
    url: str | None = None
    licensing: str | None = None
    redistributable: bool | None = None
    sha256: str | None = None
    file_size_bytes: int | None = None


def knowledge_dir(settings: Any = None) -> Path:
    """The configured KNOWLEDGE_DIR, or the repository `knowledge/` folder when empty."""
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    configured = (getattr(settings, "KNOWLEDGE_DIR", "") or "").strip()
    return Path(configured).resolve() if configured else _REPO_ROOT / "knowledge"


def _opt_str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _opt_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_sources(catalog: Any) -> list[Source]:
    """Validate a parsed sources.json document; raise SourcesError listing every problem."""
    if not isinstance(catalog, dict) or not isinstance(catalog.get("sources"), list):
        raise SourcesError(["sources.json must be an object with a 'sources' list"])
    problems: list[str] = []
    sources: list[Source] = []
    seen: set[str] = set()
    for index, raw in enumerate(catalog["sources"]):
        if not isinstance(raw, dict):
            problems.append(f"sources[{index}] is not an object")
            continue
        label = raw.get("id") if isinstance(raw.get("id"), str) else f"sources[{index}]"
        missing = [name for name in REQUIRED_FIELDS if _opt_str(raw.get(name)) is None]
        if missing:
            problems.append(f"{label}: missing {', '.join(missing)}")
            continue
        sid = raw["id"].strip()
        if sid in seen:
            problems.append(f"{sid}: duplicate id")
        seen.add(sid)
        if raw["domain"] not in DOMAINS:
            problems.append(f"{sid}: unknown domain {raw['domain']!r}")
        local_path = raw["local_path"].strip().replace("\\", "/")
        if local_path.startswith("/") or ".." in local_path.split("/") or ":" in local_path:
            problems.append(f"{sid}: local_path must be relative to the repository root")
        redistributable = raw.get("github_redistributable")
        sources.append(Source(
            id=sid,
            title=raw["title"].strip(),
            local_path=local_path,
            domain=raw["domain"],
            publisher=_opt_str(raw.get("publisher")),
            year=_opt_int(raw.get("publication_year")),
            url=_opt_str(raw.get("source_url")),
            licensing=_opt_str(raw.get("licensing_and_redistribution")),
            redistributable=redistributable if isinstance(redistributable, bool) else None,
            sha256=_opt_str(raw.get("sha256")),
            file_size_bytes=_opt_int(raw.get("file_size_bytes")),
        ))
    if problems:
        raise SourcesError(problems)
    return sources


def load_sources(base_dir: Path | None = None) -> list[Source]:
    """Read and validate `<knowledge dir>/sources.json`. The file is opened read-only."""
    path = (base_dir or knowledge_dir()) / "sources.json"
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SourcesError([f"{path.name} not found in {path.parent}"]) from None
    except (OSError, ValueError) as exc:
        raise SourcesError([f"{path.name} is unreadable: {type(exc).__name__}"]) from None
    return parse_sources(catalog)


def source_file(source: Source, base_dir: Path | None = None) -> Path:
    """Absolute path of a Source's document; `local_path` is relative to the knowledge dir's parent."""
    base = (base_dir or knowledge_dir()).resolve()
    path = (base.parent / source.local_path).resolve()
    if not path.is_relative_to(base):
        raise SourcesError([f"{source.id}: local_path resolves outside the knowledge directory"])
    return path


def parse_page_limits(raw: str) -> dict[str, int]:
    """Parse KNOWLEDGE_PAGE_LIMITS (`source_id:max_pages,...`). Empty means no limits."""
    limits: dict[str, int] = {}
    for item in (raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        sid, sep, value = item.rpartition(":")
        if not sep or not sid.strip() or not value.strip().isdigit() or int(value) < 1:
            raise ValueError(f"Invalid KNOWLEDGE_PAGE_LIMITS entry {item!r}; expected source_id:max_pages")
        limits[sid.strip()] = int(value)
    return limits
