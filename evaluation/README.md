# Correlation evaluation (Spec 05, Requirement 8)

**Synthetic results; not real-world accuracy.**

## Files

- `datasets/build_correlation_pairs_v1.py` builds `datasets/correlation_pairs_v1.json` with no randomness. Rerunning it produces a byte-identical file.
- `datasets/correlation_pairs_v1.json` holds 153 synthetic complaints and 78 labelled pairs (44 related, 34 unrelated). Each pair carries slices and a short rationale.
- `../backend/scripts/evaluate_correlation.py` scores the pairs and writes `results/correlation_v1_<embedder>.json`.

## Method

- Each complaint becomes `ComplaintSignals`, built the same way as the engine builds them. Categories are the synthetic AI candidates (confidence of at least 0.3) plus local keyword categories. A complaint with no category is treated as uncertain.
- Embedding text uses the production `select_embedding_text`. English descriptions are embedded directly. For Tamil or romanized Tamil (`description_language: "ta"`), `english_text` is treated as the English transcript. Without it, the embedding is missing.
- Pairs are scored with `score_pair` under the default `ScoringConfig`: radius 100 m, window 14 days, weights 30/30/25/10/5, proposal threshold 0.55, minimum dependency 0.40. The history signal is not provided, so it is always missing and excluded.
- The engine predicts "related" when `is_proposal_eligible` holds. A pair with a missing embedding can still be proposal-eligible when spatial, dependency and temporal evidence meet the proposal criteria, but it is never auto-eligible.
- A pair is counted as auto-eligible when `is_auto_eligible` holds. Since the Phase 3 checkpoint this requires spatial, semantic and temporal evidence each present and above the auto thresholds, and a top AI category with confidence of at least 0.7 and a margin of at least 0.2 over the second candidate on both complaints. Keyword-only categories never auto-approve.
- The semantic-only baseline predicts "related" when `semantic_from_cosine(cos) >= 0.55`. A missing embedding predicts unrelated. A threshold sweep from 0.05 to 1.00 is also reported. Its best threshold is picked on the same data, so that number is optimistic for the baseline.
- Thresholds and weights were not tuned to this dataset.

Run from `backend/`:

```
.venv\Scripts\python.exe scripts\evaluate_correlation.py                  # real all-MiniLM-L6-v2 (fastembed)
.venv\Scripts\python.exe scripts\evaluate_correlation.py --embedder fake  # deterministic hash embedder
```

The script never loads application settings or `.env`. The model name defaults to the `Settings.EMBEDDING_MODEL` field default. The cache directory comes from `EMBEDDING_CACHE_DIR` if set, otherwise `%TEMP%\fastembed_cache`.

## Results (Phase 3 final checkpoint rerun, 2026-12-03)

**Synthetic results; not real-world accuracy.** Engine version 2026.12-e1, rules 2026.12-r1. Thresholds, weights and the dataset were not changed for this rerun.

| Embedder | System | Precision | Recall | F1 | TP/FP/TN/FN |
|---|---|---|---|---|---|
| all-MiniLM-L6-v2 | Engine | 1.000 | 0.886 | 0.940 | 39/0/34/5 |
| all-MiniLM-L6-v2 | Semantic-only, threshold 0.55 | 0.652 | 0.682 | 0.667 | 30/16/18/14 |
| all-MiniLM-L6-v2 | Semantic-only, best threshold 0.25 (optimistic) | 0.695 | 0.932 | 0.796 | |
| fake-hash-384 | Engine | 0.972 | 0.795 | 0.875 | 35/1/33/9 |
| fake-hash-384 | Semantic-only, threshold 0.55 | 0.269 | 0.159 | 0.200 | 7/19/15/37 |
| fake-hash-384 | Semantic-only, best threshold 0.05 (optimistic) | 0.561 | 0.727 | 0.634 | |

Auto-eligible pairs: 14 with MiniLM and 2 with the fake embedder. None were unrelated and none were cross-category.

Comparison with the earlier run (before the stricter auto rule, the missing-semantic proposal rule and per-version embeddings): every precision, recall, F1 and confusion figure is identical, and the MiniLM auto-eligible count is unchanged at 14. The earlier README did not record the fake-embedder auto-eligible count, so that figure has no comparison. The three missing-embedding pairs (P036, P039, P040) are proposal-eligible in both runs and are not auto-eligible.

Engine false negatives with MiniLM:

- P037 and P038 have one report without coordinates. Missing location counts as 0, so the pair can never be eligible.
- P041 has one report without a timestamp, so the pair is never within the window.
- P027 is the road cave-in and waterlogging pair from the demo trio. It scored 0.545, just under the 0.55 proposal threshold.
- P028 is a pothole and a leak 70 m and about 8 days apart. It scored 0.533.

The semantic-only baseline's false positives are every text-only, out-of-window and beyond-radius hard negative. Its false negatives are mostly cross-category pairs, where the wording differs.

## Limitations

- All data is synthetic, and the same author wrote both the labels and the dependency rules. The engine's high precision therefore partly reflects agreement with its own design and does not predict field performance.
- With 78 pairs, one pair moves recall by about 2 percentage points.
- Keyword categories can turn a weak cross-domain rule into a same-domain match. For example, "electric pole" adds an electricity category. This is why the two "low dependency rule" related pairs were predicted correctly.
- Image digests are carried for duplicate-evidence cases, but the scorer does not use them.
- The history signal, the incident quorum (chaining guard) and the database search are not exercised here. Those are covered by the engine tests.

# Retrieval and intelligence evaluation (Specs 06 and 07)
**Synthetic queries and incidents; not real-world accuracy.** Measured results and limitations are recorded in `docs/KIRO_USAGE.md` (Phase 4).
- `datasets/retrieval_v1.json`: 26 queries (22 English, 2 Tamil, 2 romanized) and 5 negative or injection queries. The relevance labels are the chunk ids cited by excerpt-verified graph edges. Run from `backend/`: `.venv\Scripts\python.exe scripts\evaluate_retrieval.py` (read-only against the configured database). Output: `results/retrieval_v1.json`, with chunk ids and ranks only and no chunk text.
- `datasets/intelligence_v1.json`: 5 synthetic incidents (leak with road damage, waterlogging around a streetlight, drain blockage, an unrelated report, a prompt injection). Run from `backend/`: `.venv\Scripts\python.exe scripts\evaluate_intelligence.py --mode fake|live [--retrieval db|none]`. Output: `results/intelligence_v1_<mode>.json`. Nothing is persisted. Fake mode uses a scripted provider that invents references and measurements on purpose so the validator's removals can be counted. Live mode calls the configured Groq model on synthetic text only.

## Phase 6 retrieval comparison (live Supabase, 6,323 chunks, same dataset)

The usable-evidence gate (Spec 12) was added and the evaluation rerun with unchanged queries and labels. `results/retrieval_v1_before_phase6.json` and `results/retrieval_v1_after_phase6.json` hold both runs.

| Hybrid | Before | After |
|---|---|---|
| Recall@5 | 0.538 | 0.577 |
| Recall@6 | 0.615 | 0.577 |
| MRR | 0.373 | 0.428 |
| Source hit@6 | 0.885 | 0.846 |
| Negative queries abstaining | 0/5 | 5/5 |

Vector-only and keyword-only also abstain on 5/5 negatives after the change (2/5 each before). The four Tamil and romanized queries now return `insufficient_evidence` instead of irrelevant chunks; one romanized query lost its only correct source hit. The gate thresholds are round values chosen after inspecting the similarities and matched-term counts of the existing positive and negative queries, so this comparison is optimistic and not an independent test.
