"""Rule-based severity caps for Candidate_Risks (pure, deterministic).

The model may lower a risk's severity but never raise it above the cap from these rules.
Matching is keyword based on the consequence node id, label and aliases; first match wins.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

RISK_RULES_VERSION = "2026.12-k1"

Severity = Literal["low", "moderate", "high", "critical"]
SEVERITIES: tuple[Severity, ...] = ("low", "moderate", "high", "critical")
SEVERITY_RANK: dict[str, int] = {name: rank for rank, name in enumerate(SEVERITIES)}
DEFAULT_CAP: Severity = "moderate"

# Each term is a regex stem anchored at a word start, so "fall" does not match "rainfall".
_RULES: tuple[tuple[Severity, tuple[str, ...]], ...] = (
    ("critical", ("electric shock", "electrocut", "live conductor")),
    ("high", (
        "collaps", "sinkhole", "cave in", "caved in", "cavity", "cavities", "flood", "inundat",
        "contaminat", "accident", "injur", "fall", "falls", "falling",
    )),
    ("moderate", (
        "outage", "supply interruption", "service disruption", "darkness", "pressure loss",
        "loss of pressure", "erosion", "pavement deterioration",
    )),
    ("low", ("odour", "odor", "cosmetic")),
)

_COMPILED: tuple[tuple[Severity, re.Pattern[str]], ...] = tuple(
    (severity, re.compile(r"\b(?:" + "|".join(re.escape(t).replace(r"\ ", r"\s+") for t in terms) + r")"))
    for severity, terms in _RULES
)


def _normalize(parts: Iterable[str]) -> str:
    text = " ".join(p for p in parts if p)
    return re.sub(r"[_\-]+", " ", text.lower())


def severity_cap(node_id: str, label: str = "", aliases: Iterable[str] = ()) -> Severity:
    """Return the severity cap for a consequence node; unmatched consequences cap at moderate."""
    text = _normalize([node_id, label, *aliases])
    for severity, pattern in _COMPILED:
        if pattern.search(text):
            return severity
    return DEFAULT_CAP


def cap_severity(model_severity: str, cap: str) -> Severity:
    """The lower of the model's severity and the rule cap. Unknown values fall back to the cap."""
    if cap not in SEVERITY_RANK:
        cap = DEFAULT_CAP
    if model_severity not in SEVERITY_RANK:
        return cap  # type: ignore[return-value]
    return SEVERITIES[min(SEVERITY_RANK[model_severity], SEVERITY_RANK[cap])]
