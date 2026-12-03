"""Versioned infrastructure dependency rules and local keyword categories.

Rules describe *candidate* relationships between infrastructure domains. They
are heuristics used to rank possible links between complaints; they are not
statements of cause. Field inspection confirms causes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

RULES_VERSION: Final = "2026.12-r1"
RELATION: Final = "MAY_RELATE_TO"
KEYWORD_CONFIDENCE: Final = 0.5

DOMAINS: Final[tuple[str, ...]] = (
    "roads",
    "water_supply",
    "drainage",
    "streetlights",
    "electricity",
)


@dataclass(frozen=True)
class DependencyRule:
    a: str
    b: str
    strength: float
    description: str
    conditions: tuple[str, ...] = field(default_factory=tuple)
    relation: str = RELATION
    version: str = RULES_VERSION

    @property
    def key(self) -> frozenset[str]:
        return frozenset((self.a, self.b))


_CROSS_RULES: Final[tuple[DependencyRule, ...]] = (
    DependencyRule(
        "water_supply", "roads", 0.7,
        "A water main leak may relate to road surface damage nearby.",
        ("leak persists or recurs", "damage is near the pipe alignment"),
    ),
    DependencyRule(
        "water_supply", "drainage", 0.6,
        "Leaking supply water may relate to drain overflow or waterlogging.",
        ("water flows into drains", "drain capacity is limited"),
    ),
    DependencyRule(
        "drainage", "roads", 0.6,
        "Blocked drains and standing water may relate to road damage.",
        ("water stands on the carriageway", "repeated wet periods"),
    ),
    DependencyRule(
        "drainage", "electricity", 0.5,
        "Waterlogging may relate to electrical hazards near flooded equipment.",
        ("standing water reaches poles, cables or feeder pillars",),
    ),
    DependencyRule(
        "drainage", "streetlights", 0.4,
        "Waterlogging may relate to streetlight faults through wet junctions.",
        ("standing water reaches streetlight poles or junction boxes",),
    ),
    DependencyRule(
        "water_supply", "electricity", 0.3,
        "A water leak may relate to electrical faults if water reaches equipment.",
        ("leak is close to electrical equipment",),
    ),
    DependencyRule(
        "roads", "streetlights", 0.2,
        "Road works or damage may relate to streetlight cable faults.",
        ("excavation or damage along a lighting cable route",),
    ),
)

_SAME_DOMAIN_RULES: Final[tuple[DependencyRule, ...]] = tuple(
    DependencyRule(
        d, d, 1.0,
        f"Reports in the same domain ({d}) nearby may describe the same problem.",
        ("close in space and time",),
    )
    for d in DOMAINS
)

RULES: Final[tuple[DependencyRule, ...]] = _SAME_DOMAIN_RULES + _CROSS_RULES
_BY_KEY: Final[dict[frozenset[str], DependencyRule]] = {r.key: r for r in RULES}


def get_rule(a: str, b: str) -> DependencyRule | None:
    """Return the symmetric rule for two domains, or None when no rule exists."""
    return _BY_KEY.get(frozenset((a, b)))


def rule_strength(a: str, b: str) -> float:
    rule = get_rule(a, b)
    return rule.strength if rule else 0.0


def as_graph_edges() -> dict[str, object]:
    """Export rules as a node/edge graph that Phase 4 can load.

    Cross-domain rules are symmetric, so each is exported as two directed edges.
    Same-domain rules are self-loops.
    """
    nodes = [{"id": f"domain:{d}", "type": "domain", "label": d} for d in DOMAINS]
    edges: list[dict[str, object]] = []
    for rule in RULES:
        pairs = [(rule.a, rule.b)] if rule.a == rule.b else [(rule.a, rule.b), (rule.b, rule.a)]
        for source, target in pairs:
            edges.append(
                {
                    "source": f"domain:{source}",
                    "target": f"domain:{target}",
                    "relation": rule.relation,
                    "strength": rule.strength,
                    "description": rule.description,
                    "conditions": list(rule.conditions),
                    "version": rule.version,
                    "candidate_only": True,
                }
            )
    return {"version": RULES_VERSION, "nodes": nodes, "edges": edges}


# ------------------------------------------------------------------ #
# Local keyword categories (English and Tamil). Synthetic, curated list.
# English keywords match at a word start (so "potholes" matches "pothole");
# Tamil keywords match as substrings because Tamil words take suffixes.
# ------------------------------------------------------------------ #

KEYWORDS_EN: Final[dict[str, tuple[str, ...]]] = {
    "water_supply": ("water supply", "water pipe", "pipeline", "pipe", "leak", "tap", "burst", "drinking water"),
    "roads": ("road", "pothole", "crater", "asphalt", "tarmac", "pavement", "cave-in", "sinkhole"),
    "drainage": ("drain", "sewage", "sewer", "waterlog", "manhole", "gutter", "stagnant water", "flooded"),
    "streetlights": ("streetlight", "street light", "street lamp", "lamp post", "lamppost"),
    "electricity": ("electric", "power cut", "power outage", "live wire", "transformer", "cable", "sparking", "shock"),
}

KEYWORDS_TA: Final[dict[str, tuple[str, ...]]] = {
    "water_supply": ("குடிநீர்", "குழாய்", "கசிவு", "தண்ணீர் வரவில்லை"),
    "roads": ("சாலை", "பள்ளம்", "குழி", "ரோடு"),
    "drainage": ("வடிகால்", "கழிவுநீர்", "சாக்கடை", "தேங்கி"),
    "streetlights": ("தெருவிளக்கு", "தெரு விளக்கு", "விளக்கு"),
    "electricity": ("மின்சார", "மின்கம்ப", "மின் கம்ப", "மின்கம்பி", "மின் கம்பி", "டிரான்ஸ்பார்மர்", "மின்வெட்டு"),
}

_EN_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    domain: re.compile(r"\b(?:" + "|".join(re.escape(k) for k in words) + r")", re.IGNORECASE)
    for domain, words in KEYWORDS_EN.items()
}


def keyword_categories(text: str | None) -> dict[str, float]:
    """Return {domain: 0.5} for every domain whose keywords appear in the text."""
    if not text:
        return {}
    found: dict[str, float] = {}
    for domain, pattern in _EN_PATTERNS.items():
        if pattern.search(text):
            found[domain] = KEYWORD_CONFIDENCE
    for domain, words in KEYWORDS_TA.items():
        if any(w in text for w in words):
            found[domain] = KEYWORD_CONFIDENCE
    return found
