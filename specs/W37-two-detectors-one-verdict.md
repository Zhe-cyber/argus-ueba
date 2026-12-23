# W37 — Two detectors, one verdict

**Problem.** The autoencoder appeared as a small "second opinion" with a raw error number. A reader could not tell what
it meant or what to do with it.

**Change (display only).** Every account-day shows one verdict from the two results that already exist.

| Risk score | ML | Verdict |
|---|---|---|
| Medium / High | Unusual | Flagged by both |
| Medium / High | Normal, or no result | Rule finding |
| Low | Unusual | ML watch list (no alert) |
| Low | Normal, or no result | Normal |
| Learning | any | Still learning |

A single-event rule alert that is open on screen always reads **Rule finding** when the day's risk score is Low or still
learning, because an open alert must not be called normal.

- ML levels use the two thresholds already declared: Normal, Unusual (above the first), Very unusual (above both).
- A missing ML result is always named as missing, never as normal.
- The work queue gets a folded **ML watch list** for the last 14 days (`GET /workspace/ml-watch`).

**Also.** A finding now shows its status history: who changed it, when and why. The reasons were always stored but never
shown, which a dry run of the acceptance test found.

**Not changed.** Risk score, tiers, thresholds, model, findings, alerts and e-mails.

**Limits.** Both detectors compare a day with the same history, so "Flagged by both" is agreement, not independent
confirmation. The model did not separate the November scenario days from normal days. Whether it earns a larger role is
decided only by `specs/W36-ml-comparison-rules.md`.

**Checks.** `scripts/tests/verdict.test.mjs`, `backend/tests/test_live_ae.py`.
