"""Build evaluation/datasets/correlation_pairs_v1.json (deterministic, SYNTHETIC).

Run: python evaluation/datasets/build_correlation_pairs_v1.py

Every complaint, place and coordinate here is invented for evaluation. The
coordinates sit on a demo grid; street names are fictional. Labels are the
dataset author's judgement of whether two reports should be reviewed as one
incident. They are not field-verified and not real municipal data.

No randomness is used: rerunning produces an identical file.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).with_name("correlation_pairs_v1.json")
CREATED = "2026-12-03"
BASE_LAT, BASE_LON = 13.0400, 80.2300  # demo grid origin (synthetic)
BASE_TIME = datetime(2026, 11, 2, 6, 0, tzinfo=timezone.utc)
SITE_SPACING_DEG = 0.012  # ~1.3 km between sites so pairs never interact
M_PER_DEG_LAT = 111_320.0

complaints: list[dict] = []
pairs: list[dict] = []
_site = 0


def _offset(lat: float, lon: float, north_m: float, east_m: float) -> tuple[float, float]:
    dlat = north_m / M_PER_DEG_LAT
    dlon = east_m / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
    return round(lat + dlat, 7), round(lon + dlon, 7)


def c(description: str, cats: dict[str, float] | None = None, *, north: float = 0.0, east: float = 0.0,
      acc: float | None = 10.0, hours: float | None = 0.0, lang: str = "en", english_text: str | None = None,
      coords: bool = True, uncertain: bool = False, image_sha256: str | None = None) -> dict:
    """Complaint spec relative to the current site."""
    return {
        "description": description, "description_language": lang, "english_text": english_text,
        "category_candidates": [{"domain": d, "confidence": v} for d, v in (cats or {}).items()],
        "uncertain": uncertain, "north": north, "east": east, "acc": acc, "hours": hours,
        "coords": coords, "image_sha256": image_sha256,
    }


def _materialize(spec: dict, site: int) -> str:
    lat0 = BASE_LAT + (site // 10) * SITE_SPACING_DEG
    lon0 = BASE_LON + (site % 10) * SITE_SPACING_DEG
    t0 = BASE_TIME + timedelta(hours=3 * site)
    cid = f"C{len(complaints) + 1:03d}"
    lat, lon = _offset(lat0, lon0, spec["north"], spec["east"])
    complaints.append({
        "id": cid,
        "description": spec["description"],
        "description_language": spec["description_language"],
        "english_text": spec["english_text"],
        "category_candidates": spec["category_candidates"],
        "uncertain": spec["uncertain"],
        "latitude": lat if spec["coords"] else None,
        "longitude": lon if spec["coords"] else None,
        "gps_accuracy_m": spec["acc"] if spec["coords"] else None,
        "reported_at": (t0 + timedelta(hours=spec["hours"])).isoformat().replace("+00:00", "Z")
        if spec["hours"] is not None else None,
        "image_sha256": spec["image_sha256"],
    })
    return cid


def case(members: list[dict], links: list[tuple[int, int, bool]], slices: list[str], rationale: str) -> None:
    """One site: materialize members, then add labelled pairs between them."""
    global _site
    ids = [_materialize(m, _site) for m in members]
    for a, b, related in links:
        pairs.append({
            "id": f"P{len(pairs) + 1:03d}", "a": ids[a], "b": ids[b], "related": related,
            "slices": slices, "rationale": rationale,
        })
    _site += 1


def pair(a: dict, b: dict, related: bool, slices: list[str], rationale: str) -> None:
    case([a, b], [(0, 1, related)], slices, rationale)


W, R, D, S, E = "water_supply", "roads", "drainage", "streetlights", "electricity"
DUP1, DUP2, DUP3 = ("1" * 64), ("2" * 64), ("3" * 64)  # placeholder synthetic image digests

# ------------------------------------------------------------------ #
# Positives: same category
# ------------------------------------------------------------------ #
pair(c("Water pipe leaking near the bus stop, water gushing onto the footpath", {W: 0.9}),
     c("Drinking water pipeline burst next to the bus stop, clean water flowing continuously", {W: 0.88},
       north=20, east=15, hours=5), True, ["same_category"], "Same leak reported twice, 25 m apart, 5 h apart.")
pair(c("Tap water leaking from underground pipe outside the school gate", {W: 0.85}),
     c("Continuous water leak from the roadside pipe near the school entrance", {W: 0.8}, east=40, hours=20),
     True, ["same_category"], "Same leak outside one school gate.")
pair(c("Water supply line leaking at the corner of 3rd Cross Street", {W: 0.6}),
     c("Leak from water pipe at the 3rd Cross Street junction, a small pool is forming", {W: 0.7}, north=60, hours=48),
     True, ["same_category"], "Same junction leak; moderate AI confidence.")
pair(c("Large pothole in the middle of the road near the temple", {R: 0.9}),
     c("Deep pothole on Temple Road, two-wheelers swerving to avoid it", {R: 0.86}, east=30, hours=10),
     True, ["same_category"], "Same pothole on one road segment.")
pair(c("Road surface broken with craters after the rain", {R: 0.8}, acc=15),
     c("Several potholes on the main road, asphalt washed away", {R: 0.85}, north=70, acc=15, hours=72),
     True, ["same_category"], "Same damaged stretch of road, 70 m apart.")
pair(c("Streetlight not working on Park Avenue for three days", {S: 0.9}),
     c("Street lamp near the park is off at night, area completely dark", {S: 0.85}, east=45, hours=30),
     True, ["same_category"], "Same dark stretch near the park.")
pair(c("Three street lights in a row are off", {S: 0.8}),
     c("Streetlights on this stretch are not glowing", {S: 0.82}, north=80, hours=100),
     True, ["same_category"], "Same failed lighting circuit.")
pair(c("Drain overflowing with sewage on Market Lane", {D: 0.9}),
     c("Sewage water overflowing from the drain near the market", {D: 0.88}, east=20, hours=6),
     True, ["same_category"], "Same drain overflow.")
pair(c("Manhole cover overflowing, foul smell all along the lane", {D: 0.85}),
     c("Sewer manhole overflowing onto the street", {D: 0.8}, north=55, hours=50),
     True, ["same_category"], "Same manhole overflow.")
pair(c("Power cut in our street since morning, transformer making a loud noise", {E: 0.88}),
     c("No electricity since 6 am, the transformer near the corner is humming", {E: 0.85}, east=90, hours=4),
     True, ["same_category"], "Same transformer fault, 90 m apart.")
pair(c("Live wire hanging low from the pole near the tea shop", {E: 0.92}),
     c("Electric cable dangling dangerously near the tea shop", {E: 0.9}, north=15, hours=2),
     True, ["same_category", "safety"], "Same hanging cable.")
pair(c("Waterlogging under the subway after rain", {D: 0.85}),
     c("Rain water stagnant under the subway, vehicles getting stuck", {D: 0.8}, east=35, hours=12),
     True, ["same_category"], "Same subway waterlogging.")
pair(c("Water pipe leaking badly on the service road", {W: 0.85}, acc=40),
     c("Pipeline leak on the service road, water everywhere", {W: 0.85}, north=140, acc=40, hours=8),
     True, ["same_category", "gps_uncertain"], "Same leak; 140 m apart but both fixes have 40 m accuracy.")

# Duplicate evidence (same image digest): same incident, flagged as possible duplicate.
pair(c("Water leaking from the main pipe near the post office", {W: 0.9}, image_sha256=DUP1),
     c("Pipe leak near the post office, water flowing on road", {W: 0.88}, north=5, hours=1, image_sha256=DUP1),
     True, ["same_category", "duplicate_evidence"], "Identical photo digest; same leak.")
pair(c("Streetlight off outside the library", {S: 0.85}, image_sha256=DUP2),
     c("Streetlight off outside the library", {S: 0.85}, hours=3, image_sha256=DUP2),
     True, ["same_category", "duplicate_evidence"], "Identical text and photo digest.")
pair(c("Pothole near the petrol bunk entrance", {R: 0.8}, image_sha256=DUP3),
     c("Big pothole at the petrol bunk entrance, needs repair", {R: 0.82}, east=10, hours=26, image_sha256=DUP3),
     True, ["same_category", "duplicate_evidence"], "Identical photo digest; same pothole.")

# ------------------------------------------------------------------ #
# Positives: cross-category dependency
# ------------------------------------------------------------------ #
pair(c("Water leaking from a pipe under the road for a week", {W: 0.9}),
     c("Road surface sinking and cracking near the spot where water keeps coming up", {R: 0.85}, north=30, hours=72),
     True, ["cross_category"], "Persistent leak beside new road subsidence.")
pair(c("Burst water main flooding the street", {W: 0.9}),
     c("Big pothole has formed where water has been flowing for days", {R: 0.8}, east=50, hours=120),
     True, ["cross_category"], "Pothole formed along the leak's flow path.")
pair(c("Pipeline leak, water running straight into the drain", {W: 0.85}),
     c("Drain overflowing even though it has not rained", {D: 0.85}, north=40, hours=24),
     True, ["cross_category"], "Supply water feeding a dry-weather drain overflow.")
pair(c("Clean water leaking continuously near the park gate", {W: 0.85}),
     c("Waterlogging near the park entrance, stagnant water for two days", {D: 0.8}, east=60, hours=36),
     True, ["cross_category"], "Leak beside persistent waterlogging.")
pair(c("Blocked drain, water standing on the road for days", {D: 0.85}),
     c("Road damaged with potholes where the water stands", {R: 0.8}, north=25, hours=48),
     True, ["cross_category"], "Standing drain water on the damaged carriageway.")
pair(c("Sewage overflow on the main road", {D: 0.85}),
     c("Road surface peeling near the overflowing manhole", {R: 0.8, D: 0.4}, east=45, hours=30),
     True, ["cross_category"], "Road damage next to an overflowing manhole.")
pair(c("Waterlogged street, water reaching the transformer base", {D: 0.8, E: 0.4}),
     c("Sparking from the transformer near the flooded area", {E: 0.85}, north=30, hours=3),
     True, ["cross_category", "safety"], "Flood water at the transformer that is sparking.")
pair(c("Lane is flooded after the rain", {D: 0.8}),
     c("Power outage in the flooded lane, the feeder pillar is under water", {E: 0.85, D: 0.4}, east=50, hours=5),
     True, ["cross_category", "safety"], "Outage at a submerged feeder pillar.")
case([c("Water pipe leak on Gandhi Street near the ration shop", {W: 0.9}),
      c("Road caving in near the ration shop, cracks are spreading", {R: 0.85}, north=35, hours=30),
      c("Waterlogging in front of the ration shop", {D: 0.8}, east=55, hours=50)],
     [(0, 1, True), (0, 2, True), (1, 2, True)], ["cross_category", "demo_trio"],
     "Demo trio: leak, road cave-in and waterlogging around one shop.")
pair(c("Pothole near the junction is getting bigger every day", {R: 0.8}),
     c("Water pipe leaking near the junction", {W: 0.85}, north=70, hours=200),
     True, ["cross_category"], "Growing pothole near a leak; plausible link worth review.")

# ------------------------------------------------------------------ #
# Positives: Tamil and romanized Tamil (english_text = English transcript)
# ------------------------------------------------------------------ #
pair(c("குடிநீர் குழாய் உடைந்து தண்ணீர் வீணாகிறது", {W: 0.85}, lang="ta",
       english_text="Drinking water pipe is broken and water is being wasted"),
     c("Water pipe broken, drinking water wasting on the road", {W: 0.88}, north=30, hours=8),
     True, ["same_category", "tamil"], "Same broken pipe reported in Tamil and English.")
pair(c("சாலையில் பெரிய பள்ளம் உள்ளது", {R: 0.85}, lang="ta", english_text="There is a big pothole on the road"),
     c("ரோடு நடுவில் ஆழமான குழி", {R: 0.8}, east=40, hours=20, lang="ta",
       english_text="Deep pit in the middle of the road"),
     True, ["same_category", "tamil"], "Same pothole, both Tamil.")
pair(c("தெரு விளக்கு மூன்று நாட்களாக எரியவில்லை", {S: 0.85}, lang="ta",
       english_text="Street light has not been burning for three days"),
     c("Streetlight dead for the last few days", {S: 0.85}, north=50, hours=40),
     True, ["same_category", "tamil"], "Same dark streetlight.")
pair(c("Theru vilakku eriyala, romba iruttaa irukku", {S: 0.7}, lang="ta",
       english_text="Street light is not on, it is very dark"),
     c("Street lamp off near the bakery", {S: 0.8}, east=35, hours=10),
     True, ["same_category", "tamil", "romanized"], "Romanized Tamil and English for one lamp.")
pair(c("Saakkadai thanni road-la odudhu", {D: 0.75}, lang="ta", english_text="Sewage water is flowing on the road"),
     c("Sewage overflow from the drain onto the street", {D: 0.85}, north=25, hours=6),
     True, ["same_category", "tamil", "romanized"], "Same sewage overflow.")
pair(c("சாக்கடை தண்ணீர் தேங்கி நிற்கிறது", {D: 0.8}, lang="ta", english_text="Sewage water is stagnating"),
     c("Road damaged near the stagnant sewage", {R: 0.8}, east=40, hours=30),
     True, ["cross_category", "tamil"], "Stagnant sewage beside road damage.")
pair(c("குழாய் கசிவு, தண்ணீர் வீணாகிறது", {W: 0.85}, lang="ta", english_text="Pipe leak, water is being wasted"),
     c("சாலையில் பள்ளம், தண்ணீர் ஓடுகிறது", {R: 0.8}, north=45, hours=50, lang="ta",
       english_text="Pothole on the road, water is flowing"),
     True, ["cross_category", "tamil"], "Leak and pothole with flowing water.")
pair(c("மின்கம்பி அறுந்து கிடக்கிறது", {E: 0.8}, lang="ta"),
     c("Electric wire snapped and lying on the road", {E: 0.85}, east=20, hours=2),
     True, ["same_category", "tamil", "missing_embedding", "safety"],
     "Same snapped wire; Tamil report has no English text so its embedding is missing.")

# ------------------------------------------------------------------ #
# Positives with missing evidence
# ------------------------------------------------------------------ #
pair(c("Water leaking from the valve near the water tank", {W: 0.85}, coords=False),
     c("Valve leak near the overhead water tank", {W: 0.85}, hours=6),
     True, ["same_category", "missing_coords"], "Same valve leak; one report has no location.")
pair(c("Drain blocked and overflowing near the bus depot", {D: 0.85}),
     c("Bus depot drain overflowing with sewage", {D: 0.85}, coords=False, hours=12),
     True, ["same_category", "missing_coords"], "Same drain; one report has no location.")
pair(c("", {W: 0.8}, uncertain=True),
     c("Water pipe leaking beside the community hall", {W: 0.85}, north=20, hours=3),
     True, ["same_category", "missing_embedding"], "Photo-only report (no text) of the same leak.")
pair(c("Thanni pipe odanjiduchu", {W: 0.7}, lang="ta"),
     c("Water pipe broken near the vegetable market", {W: 0.85}, east=30, hours=4),
     True, ["same_category", "tamil", "romanized", "missing_embedding"],
     "Romanized Tamil without English text; same broken pipe.")
pair(c("Streetlight flickering and off near the bus shelter", {S: 0.85}, hours=None),
     c("Street lamp at the bus shelter not working", {S: 0.85}, north=20, hours=5),
     True, ["same_category", "missing_time"], "Same lamp; one report lacks a timestamp.")

# ------------------------------------------------------------------ #
# Ambiguous cross-category (author judgement noted in rationale)
# ------------------------------------------------------------------ #
pair(c("Waterlogging around the streetlight pole, the junction box is under water", {D: 0.85}),
     c("Streetlight not working since the flooding", {S: 0.85}, north=20, hours=10),
     True, ["cross_category", "ambiguous"], "Judged related: water reaches the junction box.")
pair(c("Leaking pipe spraying water onto the electric pole", {W: 0.85}),
     c("Power fluctuations and sparks from the pole", {E: 0.85}, east=15, hours=2),
     True, ["cross_category", "ambiguous", "low_dependency_rule", "safety"],
     "Judged related: water spraying on the sparking pole; rule strength is only 0.3.")
pair(c("Road dug up for cable laying and left open", {R: 0.85}),
     c("Streetlights went off after the road digging", {S: 0.85}, north=30, hours=24),
     True, ["cross_category", "ambiguous", "low_dependency_rule"],
     "Judged related: excavation along the lighting cable route; rule strength is only 0.2.")
pair(c("Drain blocked with plastic waste", {D: 0.8}),
     c("Pothole on the side of the road", {R: 0.8}, east=90, hours=240),
     False, ["cross_category", "ambiguous", "hard_negative"],
     "Judged unrelated: no standing water mentioned, 90 m and 10 days apart.")

# ------------------------------------------------------------------ #
# Hard negatives: proximity only (adjacent, unrelated)
# ------------------------------------------------------------------ #
_prox = ["hard_negative", "proximity_only"]
pair(c("Streetlight not working at the bus stop", {S: 0.85}),
     c("Pothole right next to the bus stop", {R: 0.85}, east=10, hours=2), False, _prox,
     "Adjacent but unrelated: lamp failure and pothole.")
pair(c("Power cut in the whole street since noon", {E: 0.85}),
     c("Pothole outside house number 12", {R: 0.85}, north=20, hours=3), False, _prox,
     "Outage and pothole; no rule connects them.")
pair(c("Water pipe leaking near the temple tank", {W: 0.85}),
     c("Streetlight off near the temple tank", {S: 0.85}, east=15, hours=4), False, _prox,
     "Leak and lamp failure, no water near the lamp.")
pair(c("Transformer failed, no power in the colony", {E: 0.85}),
     c("Drain blocked with garbage, no overflow yet", {D: 0.8}, north=30, hours=6), False, _prox,
     "Outage and a dry blocked drain; no flooding involved.")
pair(c("Streetlight bulb fused near the playground", {S: 0.85}),
     c("Drain clogged with leaves near the playground", {D: 0.8}, east=25, hours=5), False, _prox,
     "Fused bulb and a clogged drain without waterlogging.")
pair(c("Electricity meter box door broken", {E: 0.8}),
     c("Road shoulder eroded near the culvert", {R: 0.8}, north=35, hours=8), False, _prox,
     "Unrelated electrical and road issues.")
pair(c("தெரு விளக்கு எரியவில்லை", {S: 0.85}, lang="ta", english_text="Street light is not burning"),
     c("Water pipe leak at the street corner", {W: 0.85}, east=20, hours=3), False, _prox + ["tamil"],
     "Lamp failure (Tamil) and a leak; no rule connects them.")
pair(c("Current illa, transformer problem", {E: 0.8}, lang="ta", english_text="No current, transformer problem"),
     c("Pothole near the milk booth", {R: 0.85}, north=15, hours=2), False, _prox + ["tamil", "romanized"],
     "Outage (romanized Tamil) and a pothole.")
pair(c("Speed breaker paint faded on the school road", {R: 0.75}),
     c("Streetlight pole leaning slightly", {S: 0.8}, east=30, hours=12), False, _prox,
     "Road marking and leaning pole; unrelated.")
pair(c("Low water pressure in the taps since yesterday", {W: 0.75}),
     c("Power cut in the evening for two hours", {E: 0.8}, north=40, hours=10), False, _prox,
     "Pressure drop and a short outage; no evidence of a link.")

# ------------------------------------------------------------------ #
# Hard negatives: text only (same wording, far apart)
# ------------------------------------------------------------------ #
_text = ["hard_negative", "text_only"]
pair(c("Large pothole in the middle of the road near the temple", {R: 0.9}),
     c("Large pothole in the middle of the road near the temple", {R: 0.9}, north=2000, hours=5), False, _text,
     "Identical wording, 2 km apart: different temples and potholes.")
pair(c("Streetlight not working for three days", {S: 0.85}),
     c("Streetlight not working for three days", {S: 0.85}, east=2500, hours=8), False, _text,
     "Identical wording, 2.5 km apart.")
pair(c("Water pipe leaking near the bus stop", {W: 0.85}),
     c("Water pipe leaking near the bus stop", {W: 0.85}, north=1800, hours=12), False, _text,
     "Identical wording, 1.8 km apart.")
pair(c("Drain overflowing with sewage", {D: 0.85}),
     c("Sewage overflowing from the drain", {D: 0.85}, east=3000, hours=2), False, _text,
     "Near-identical wording, 3 km apart.")
pair(c("சாலையில் பெரிய பள்ளம் உள்ளது", {R: 0.85}, lang="ta", english_text="There is a big pothole on the road"),
     c("சாலையில் பெரிய பள்ளம் உள்ளது", {R: 0.85}, north=2000, hours=6, lang="ta",
       english_text="There is a big pothole on the road"), False, _text + ["tamil"],
     "Identical Tamil wording, 2 km apart.")
pair(c("Pothole on the main road", {R: 0.85}, acc=5),
     c("Pothole on the main road", {R: 0.85}, east=160, acc=5, hours=4), False, _text + ["beyond_radius"],
     "Two potholes 160 m apart on the same road (accurate GPS).")
pair(c("No power since morning", {E: 0.85}),
     c("No power since morning", {E: 0.85}, north=1500, hours=1), False, _text,
     "Identical wording, 1.5 km apart; different feeders assumed.")
pair(c("Waterlogging on the road after rain", {D: 0.85}),
     c("Waterlogging on the road after rain", {D: 0.85}, east=2200, hours=3), False, _text,
     "Identical wording, 2.2 km apart.")

# ------------------------------------------------------------------ #
# Hard negatives: beyond radius, same category, different problems
# ------------------------------------------------------------------ #
_far = ["hard_negative", "beyond_radius"]
pair(c("Water leaking from the pipe joint near house 4", {W: 0.85}),
     c("Pipe leak near the apartment complex gate", {W: 0.85}, north=400, hours=10), False, _far,
     "Two leaks 400 m apart on different lines.")
pair(c("Streetlight off at the north end of the street", {S: 0.85}),
     c("Streetlight off near the south end bus stop", {S: 0.85}, east=300, hours=20), False, _far,
     "Two lamp failures 300 m apart.")
pair(c("Pothole near the railway gate", {R: 0.85}),
     c("Pothole near the flyover ramp", {R: 0.85}, north=600, hours=30), False, _far,
     "Different potholes 600 m apart.")
pair(c("Drain blocked near the school", {D: 0.85}),
     c("Drain overflow near the hospital", {D: 0.85}, east=500, hours=15), False, _far,
     "Different drains 500 m apart.")
pair(c("Waterlogging near the market", {D: 0.85}),
     c("Streetlight not working near the market", {S: 0.85}, north=300, hours=6), False, _far,
     "Different issues 300 m apart.")

# ------------------------------------------------------------------ #
# Hard negatives: outside the time window
# ------------------------------------------------------------------ #
_old = ["hard_negative", "out_of_window"]
pair(c("Water pipe leaking near the bus stop", {W: 0.85}),
     c("Water pipe leaking again near the bus stop", {W: 0.85}, north=10, hours=720), False, _old,
     "Same spot 30 days later: a separate occurrence (recurrence belongs to history).")
pair(c("Streetlight not working near the clinic", {S: 0.85}),
     c("Streetlight near the clinic is off", {S: 0.85}, east=20, hours=480), False, _old,
     "Same lamp 20 days later; treated as a new failure.")
pair(c("Pothole in front of the bank", {R: 0.85}),
     c("Pothole in front of the bank again", {R: 0.85}, north=15, hours=1080), False, _old,
     "45 days apart.")
pair(c("Drain overflowing on 5th Street", {D: 0.85}),
     c("5th Street drain overflowing", {D: 0.85}, east=25, hours=384), False, _old,
     "16 days apart, just outside the 14-day window.")

# ------------------------------------------------------------------ #
# Hard negatives: low-strength dependency rule (roads-streetlights, water-electricity)
# ------------------------------------------------------------------ #
_low = ["hard_negative", "low_dependency_rule"]
pair(c("Pothole near the school entrance", {R: 0.85}),
     c("Streetlight flickering near the school entrance", {S: 0.85}, east=20, hours=4), False, _low,
     "Pothole and flickering lamp; no excavation or cable damage.")
pair(c("Water leaking from the tap at the public fountain", {W: 0.85}),
     c("Power outage on the street since evening", {E: 0.85}, north=40, hours=6), False, _low,
     "Leak far from electrical equipment; outage is area-wide.")
pair(c("Road resurfacing left loose gravel", {R: 0.8}),
     c("Streetlight bulb missing", {S: 0.8}, east=60, hours=36), False, _low,
     "Gravel and a missing bulb; unrelated.")

# ------------------------------------------------------------------ #
# Unrelated: different place, time and domain
# ------------------------------------------------------------------ #
_unrel = ["hard_negative", "unrelated"]
pair(c("Water pipe burst near the stadium", {W: 0.9}),
     c("Streetlight off near the college", {S: 0.85}, north=1200, hours=500), False, _unrel, "Nothing shared.")
pair(c("Transformer sparking near the hospital", {E: 0.9}),
     c("Pothole near the ferry jetty", {R: 0.85}, east=2500, hours=50), False, _unrel, "Nothing shared.")
pair(c("Sewage overflow in the fish market", {D: 0.85}),
     c("Low water pressure in the hills colony", {W: 0.7}, north=3000, hours=400), False, _unrel, "Nothing shared.")


def main() -> None:
    ids = {c["id"] for c in complaints}
    assert all(p["a"] in ids and p["b"] in ids for p in pairs)
    doc = {
        "version": "correlation_pairs_v1",
        "synthetic": True,
        "created": CREATED,
        "disclaimer": (
            "SYNTHETIC evaluation data. All complaints, places and coordinates are invented; labels are "
            "author judgements, not field-verified outcomes. Results on this dataset do not represent "
            "real-world accuracy."
        ),
        "area": {"name": "Fictional demo grid (synthetic)", "origin": [BASE_LAT, BASE_LON],
                 "note": "Each case uses its own site about 1.3 km from the others."},
        "fields": {
            "english_text": "English transcript of the report, used for embedding Tamil text; null if unavailable.",
            "category_candidates": "Synthetic AI classification candidates (domain, confidence).",
            "image_sha256": "Placeholder digest; equal values mark duplicate evidence. Not used by the scorer.",
            "related": "True when the author judges both reports should be reviewed as one incident.",
        },
        "counts": {"complaints": len(complaints), "pairs": len(pairs),
                   "related": sum(p["related"] for p in pairs),
                   "unrelated": sum(not p["related"] for p in pairs)},
        "complaints": complaints,
        "pairs": pairs,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(pairs)} pairs, {len(complaints)} complaints)")


if __name__ == "__main__":
    main()
