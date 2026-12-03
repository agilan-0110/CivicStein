"""Evaluate the correlation engine on the synthetic labelled pair dataset (Spec 05, Requirement 8).

Usage (from backend/):
    python scripts/evaluate_correlation.py [--embedder fastembed|fake] [--dataset PATH] [--out PATH]

Pure and DB-free: complaints become `ComplaintSignals` and pairs are scored with
`score_pair` under default `ScoringConfig` values. The engine predicts "related"
when `is_proposal_eligible` holds. The baseline predicts "related" when the
semantic score alone reaches the proposal threshold; a threshold sweep is also
reported and labelled as optimistic because it is chosen on the same data.

Settings are not loaded (no .env, no database). The fastembed model name and
cache directory come from EMBEDDING_MODEL / EMBEDDING_CACHE_DIR environment
variables, else the Settings field default model and %TEMP%/fastembed_cache.

SYNTHETIC results; not real-world accuracy.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.intelligence.correlation.rules import RULES_VERSION  # noqa: E402
from app.intelligence.correlation.scoring import (  # noqa: E402
    COMPONENTS,
    ENGINE_VERSION,
    ComplaintSignals,
    ScoringConfig,
    ai_category_confidences,
    build_categories,
    cosine,
    is_auto_eligible,
    is_proposal_eligible,
    score_pair,
    semantic_from_cosine,
)
from app.intelligence.embeddings import (  # noqa: E402
    Embedder,
    EmbeddingUnavailable,
    FakeEmbedder,
    FastEmbedEmbedder,
    select_embedding_text,
)

REPO = BACKEND.parent
DEFAULT_DATASET = REPO / "evaluation" / "datasets" / "correlation_pairs_v1.json"
RESULTS_DIR = REPO / "evaluation" / "results"
DISCLAIMER = "SYNTHETIC results; not real-world accuracy."
HARD_NEGATIVE_SLICES = ("proximity_only", "text_only", "out_of_window", "low_dependency_rule", "beyond_radius")
REPORT_SLICES = ("same_category", "cross_category", "hard_negative", *HARD_NEGATIVE_SLICES, "tamil", "romanized",
                 "missing_coords", "missing_embedding", "missing_time", "duplicate_evidence", "ambiguous", "safety")


# ------------------------------------------------------------------ #
# Embedders
# ------------------------------------------------------------------ #

def default_model_name() -> str:
    from app.core.config import Settings  # class only; never instantiated, so no .env is read

    return str(Settings.model_fields["EMBEDDING_MODEL"].default)


def make_embedder(name: str) -> Embedder:
    if name == "fake":
        return FakeEmbedder()
    if name == "fastembed":
        model = os.environ.get("EMBEDDING_MODEL") or default_model_name()
        cache = os.environ.get("EMBEDDING_CACHE_DIR") or str(Path(tempfile.gettempdir()) / "fastembed_cache")
        return FastEmbedEmbedder(model, cache)
    raise ValueError(f"unknown embedder: {name}")


# ------------------------------------------------------------------ #
# Dataset -> signals
# ------------------------------------------------------------------ #

def load_dataset(path: Path = DEFAULT_DATASET) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("synthetic") is not True:
        raise ValueError("dataset must be marked synthetic")
    return data


def _analyses(item: dict[str, Any]) -> list[SimpleNamespace]:
    """The dataset's english_text is modelled as the English part of an `ok` transcription."""
    english = item.get("english_text")
    if not english:
        return []
    return [SimpleNamespace(kind="transcription", status="ok", version=1,
                            result={"english_text": english, "language": item.get("description_language", "en")})]


def embedding_text(item: dict[str, Any]) -> str | None:
    """Same selection as production: English description, else English transcript, else missing."""
    complaint = SimpleNamespace(description=item.get("description") or "", analysis_version=1,
                                description_language=item.get("description_language", "en"))
    selection = select_embedding_text(complaint, _analyses(item))
    return selection[0] if selection else None


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def build_signals(item: dict[str, Any], vector: list[float] | None) -> ComplaintSignals:
    """Mirror the engine: AI candidates plus keyword categories over description and transcript."""
    texts = [item.get("description") or "", item.get("english_text") or ""]
    categories = build_categories(item.get("category_candidates") or [], "\n".join(t for t in texts if t))
    return ComplaintSignals(
        created_at=_parse_time(item.get("reported_at")),
        latitude=item.get("latitude"),
        longitude=item.get("longitude"),
        accuracy_m=item.get("gps_accuracy_m"),
        categories=categories,
        uncertain=bool(item.get("uncertain")) or not categories,
        embedding=vector,
        ai_categories=ai_category_confidences(item.get("category_candidates") or []),
    )


def embed_all(complaints: list[dict[str, Any]], embedder: Embedder) -> dict[str, list[float] | None]:
    texts = {c["id"]: embedding_text(c) for c in complaints}
    present = [cid for cid, t in texts.items() if t]
    vectors = embedder.embed([texts[cid] for cid in present]) if present else []
    out: dict[str, list[float] | None] = {cid: None for cid in texts}
    out.update(zip(present, vectors))
    return out


# ------------------------------------------------------------------ #
# Metrics
# ------------------------------------------------------------------ #

def confusion(labels: list[bool], preds: list[bool]) -> dict[str, int]:
    return {
        "tp": sum(lab and p for lab, p in zip(labels, preds)),
        "fp": sum((not lab) and p for lab, p in zip(labels, preds)),
        "tn": sum((not lab) and (not p) for lab, p in zip(labels, preds)),
        "fn": sum(lab and (not p) for lab, p in zip(labels, preds)),
    }


def metrics(labels: list[bool], preds: list[bool]) -> dict[str, Any]:
    cm = confusion(labels, preds)
    tp, fp, fn = cm["tp"], cm["fp"], cm["fn"]
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall > 0 else
          (0.0 if precision is not None or recall is not None else None))
    accuracy = (cm["tp"] + cm["tn"]) / len(labels) if labels else None
    r = lambda v: None if v is None else round(v, 4)  # noqa: E731
    return {"n": len(labels), "precision": r(precision), "recall": r(recall), "f1": r(f1),
            "accuracy": r(accuracy), "confusion": cm}


def threshold_sweep(labels: list[bool], scores: list[float | None]) -> dict[str, Any]:
    """Semantic-only baseline at thresholds 0.05..1.00 (missing semantic predicts unrelated)."""
    rows = []
    for step in range(1, 21):
        t = round(step * 0.05, 2)
        m = metrics(labels, [s is not None and s >= t for s in scores])
        rows.append({"threshold": t, "precision": m["precision"], "recall": m["recall"], "f1": m["f1"]})
    best = max(rows, key=lambda row: (row["f1"] or 0.0, -row["threshold"]))
    return {"best": best, "rows": rows,
            "note": "Best threshold is chosen on this same synthetic data, so it is optimistic for the baseline."}


# ------------------------------------------------------------------ #
# Evaluation
# ------------------------------------------------------------------ #

def evaluate(dataset: dict[str, Any], embedder: Embedder, config: ScoringConfig | None = None) -> dict[str, Any]:
    cfg = config or ScoringConfig()
    by_id = {c["id"]: c for c in dataset["complaints"]}
    vectors = embed_all(dataset["complaints"], embedder)
    signals = {cid: build_signals(item, vectors[cid]) for cid, item in by_id.items()}

    rows = []
    for p in dataset["pairs"]:
        b = score_pair(signals[p["a"]], signals[p["b"]], config=cfg)
        va, vb = vectors[p["a"]], vectors[p["b"]]
        cos = cosine(va, vb) if va and vb else None
        sem = semantic_from_cosine(cos) if cos is not None else None
        rows.append({
            "id": p["id"], "a": p["a"], "b": p["b"], "related": bool(p["related"]), "slices": p["slices"],
            "engine_pred": is_proposal_eligible(b, cfg),
            "auto_eligible": is_auto_eligible(b, cfg),
            "baseline_pred": sem is not None and sem >= cfg.proposal_threshold,
            "semantic": None if sem is None else round(sem, 4),
            "cosine": None if cos is None else round(cos, 4),
            "total": round(b.total, 4),
            "components": {n: (None if b.value(n) is None else round(b.value(n), 4)) for n in COMPONENTS},
            "missing": b.missing,
            "distance_m": b.distance_m,
            "cross_category": b.cross_category,
        })

    labels = [r["related"] for r in rows]

    def slice_report(key: str) -> dict[str, Any]:
        rs = [r for r in rows if key in r["slices"]]
        lab = [r["related"] for r in rs]
        return {"pairs": len(rs), "related": sum(lab),
                "engine": metrics(lab, [r["engine_pred"] for r in rs]),
                "baseline_semantic": metrics(lab, [r["baseline_pred"] for r in rs])}

    auto = [r for r in rows if r["auto_eligible"]]
    return {
        "disclaimer": DISCLAIMER,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": {"version": dataset.get("version"), "created": dataset.get("created"),
                    "synthetic": dataset.get("synthetic"), "pairs": len(rows), "related": sum(labels),
                    "unrelated": len(labels) - sum(labels)},
        "engine_version": ENGINE_VERSION,
        "rules_version": RULES_VERSION,
        "embedder": {"model": embedder.model_name, "dims": embedder.dims,
                     "missing_embeddings": sorted(cid for cid, v in vectors.items() if v is None)},
        "config": {k: getattr(cfg, k) for k in cfg.__dataclass_fields__},
        "prediction_rule": "engine: is_proposal_eligible; baseline: semantic score >= proposal_threshold",
        "engine": metrics(labels, [r["engine_pred"] for r in rows]),
        "baseline_semantic": {"threshold": cfg.proposal_threshold,
                              **metrics(labels, [r["baseline_pred"] for r in rows])},
        "baseline_semantic_sweep": threshold_sweep(labels, [r["semantic"] for r in rows]),
        "auto_eligible": {"count": len(auto), "unrelated_among_them": sum(not r["related"] for r in auto),
                          "cross_category_among_them": sum(r["cross_category"] for r in auto)},
        "slices": {k: slice_report(k) for k in REPORT_SLICES if any(k in r["slices"] for r in rows)},
        "misclassified": {
            "engine_false_positives": [r["id"] for r in rows if r["engine_pred"] and not r["related"]],
            "engine_false_negatives": [r["id"] for r in rows if not r["engine_pred"] and r["related"]],
            "baseline_false_positives": [r["id"] for r in rows if r["baseline_pred"] and not r["related"]],
            "baseline_false_negatives": [r["id"] for r in rows if not r["baseline_pred"] and r["related"]],
        },
        "pairs": rows,
    }


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.3f}"


def render(report: dict[str, Any]) -> str:
    e, b, best = report["engine"], report["baseline_semantic"], report["baseline_semantic_sweep"]["best"]
    lines = [
        f"== Correlation evaluation: {DISCLAIMER} ==",
        f"dataset {report['dataset']['version']}: {report['dataset']['pairs']} pairs "
        f"({report['dataset']['related']} related / {report['dataset']['unrelated']} unrelated)",
        f"engine {report['engine_version']}, rules {report['rules_version']}, embedder {report['embedder']['model']}",
        f"missing embeddings: {', '.join(report['embedder']['missing_embeddings']) or 'none'}",
        "",
        f"{'system':<34}{'precision':>10}{'recall':>8}{'f1':>8}   confusion",
    ]
    for name, m in (("engine (proposal-eligible)", e),
                    (f"semantic-only >= {b['threshold']:.2f}", b),
                    (f"semantic-only best t={best['threshold']:.2f} *", best)):
        cm = m.get("confusion")
        cm_s = f"tp={cm['tp']} fp={cm['fp']} tn={cm['tn']} fn={cm['fn']}" if cm else ""
        lines.append(f"{name:<34}{_fmt(m['precision']):>10}{_fmt(m['recall']):>8}{_fmt(m['f1']):>8}   {cm_s}")
    lines.append("* threshold chosen on this same data (optimistic for the baseline)")
    a = report["auto_eligible"]
    lines += ["", f"auto-eligible pairs: {a['count']} (unrelated: {a['unrelated_among_them']}, "
                  f"cross-category: {a['cross_category_among_them']})", "",
              f"{'slice':<22}{'pairs':>6}{'rel':>5}   engine tp/fp/tn/fn    baseline tp/fp/tn/fn"]
    for k, s in report["slices"].items():
        ec, bc = s["engine"]["confusion"], s["baseline_semantic"]["confusion"]
        lines.append(f"{k:<22}{s['pairs']:>6}{s['related']:>5}   "
                     f"{ec['tp']:>3}/{ec['fp']}/{ec['tn']}/{ec['fn']:<12}"
                     f"{bc['tp']:>3}/{bc['fp']}/{bc['tn']}/{bc['fn']}")
    mis = report["misclassified"]
    lines += ["", *(f"{k}: {', '.join(v) or 'none'}" for k, v in mis.items()), "", DISCLAIMER]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--embedder", choices=("fastembed", "fake"), default="fastembed")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        report = evaluate(load_dataset(args.dataset), make_embedder(args.embedder))
    except EmbeddingUnavailable as exc:
        print(f"embedding model unavailable ({exc.code}); try --embedder fake", file=sys.stderr)
        return 2
    out = args.out or RESULTS_DIR / f"correlation_v1_{args.embedder}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(render(report))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
