# W36 — Rules for comparing three ML detectors on later live days

Written 23 December 2026 (MYT), before any day it calibrates or tests on. These rules count from the commit pushed
to GitHub and e-mailed to the supervisor, which must happen **before 29 December 2026**. After that nothing here
changes. A needed change becomes version 2, and both versions are reported.

## 1. Question

Argus alerts on a rule-based risk score. A small autoencoder runs beside it and never alerts. On its first live days
it did not separate scenario days from normal ones. The question is:

> Does any unsupervised model, trained only on normal account-days, stay quiet on normal days **and** notice
> changes that the risk score rates Low?

## 2. Data

Accounts: the 12 lab workload accounts (6 AWS roles, 6 Cloudflare service tokens). They are scripted machine workloads,
not people. One row is one account on one Malaysian calendar day. Inputs are the nine features in
`backend/live_ae.py` (`FEATURES`), unchanged. A day needs at least 5 earlier active days within 28 days; otherwise it is
Learning and is not used.

| Part | Dates (MYT) | Planned rows | Used for |
|---|---|---|---|
| Fit and validation | up to 26 Nov 2026 | what is stored | training only |
| History only | 24–28 Dec 2026 | none | gives each account its 5 days |
| Calibration | 29 Dec 2026 – 1 Jan 2027 | 48 | alert threshold only |
| **Test** | **2–6 Jan 2027** | **60** | the result, once |

- Validation is the latest whole dates that together hold at least 20% of the rows up to 26 November. The rest is fit.
- Scenario account-days are excluded from fit and validation. The November data has been looked at before, so it is
  never used for calibration or testing.
- A calibration or test day counts only if it passes the coverage rule in `specs/L7-live-evaluation-rules.md` §3, as
  clarified in `specs/L7b-coverage-clarification.md`. Excluded days are listed with the reason.
- No scripted scenario may run on these accounts from 24 December to 6 January.
- Planned rows come from the workload schedule, not from collected data. If earlier December days are already stored,
  they count as history but add no calibration or test rows.

## 3. Models

All three get the same fit rows, standardised with the fit mean and standard deviation (a constant column gets scale 1).
There is no tuning and no second configuration.

| Order | Model | Score |
|---|---|---|
| 1 | z-score | `max(0, z1 … z9)` |
| 2 | Isolation Forest | scikit-learn, 200 trees, otherwise default settings, seed 42; score = `-score_samples` |
| 3 | Autoencoder | 9-6-3-6-9 with the training settings of `METHOD` in `backend/live_ae.py`; score = mean squared error |

Validation rows are used only to choose the autoencoder's checkpoint. The autoencoder now live (v2) is reported for
reference at its existing threshold. It cannot be chosen.

**Threshold.** One per model, from `scripts/live_daily_method.empirical_threshold` on the calibration rows (5% budget).
A day is flagged if its score is strictly above it. There is one threshold for all accounts because four calibration
days per account are too few to set one each.

## 4. Changed days

Real misuse is not available, so every eligible test day is copied and changed in four fixed ways. History is not
changed, and nothing is sent to a provider.

| Kind | Change to the copy |
|---|---|
| Other hours | every event moves 12 hours, within the same date |
| Burst | every event appears 10 times |
| Account switch | events are replaced by those of the next persona on the same provider and date (06 → 01) |
| New actions | three events are added, copied from the day's first event, with action names `ArgusTestAction1` to `3` |

An account switch with no eligible partner day is skipped and counted. The frozen risk score (v1.2) and all models
score the same copies. A copy the risk score rates **Low** is a **rule-missed day**.

## 5. Pass rule

A model passes only if both hold on the test days:

1. **Quiet:** it flags at most 5% of the unchanged days (at most 3 of 60).
2. **Useful:** in at least two of the four kinds, **one of them the account switch**, it flags at least half of the
   rule-missed days. A kind counts only if it has at least 10 rule-missed days.

The account switch is required because it is the change closest to a stolen account. Other hours and burst each move one
feature a lot, so almost any model notices them; on their own they would make the test too easy.

If several pass, the one that flags the most rule-missed days in total is chosen. A tie goes to the earlier model in §3.

**With fewer than 40 eligible unchanged test days, or fewer than 20 calibration days, the result is inconclusive.** The
dates are not extended.

## 6. What happens next

- **A model passes:** it may replace v2 beside the risk score. Letting it raise alerts is a separate decision, made with
  the supervisor. It is never added into the risk score.
- **None passes, or inconclusive:** v2 stays as a watch list that never alerts, and the result is reported as it is.

## 7. Running it once

- The script is `scripts/ml_comparison.py`. It was tested on made-up data only and is committed together with these rules.
- It runs once, on or after 8 January 2027, when the 24-hour wait for the last test day is over. A rerun is allowed only
  if the script crashes before it prints any score; the crash is reported.
- Until then nobody computes these features or runs these models on days from 24 December onward. Health checks (event
  counts, last event time, collector status) are allowed. The live site keeps showing the risk score and v2; that is
  disclosed, and it changes nothing here.

No software update or planned stop longer than 30 minutes takes place between 07:00 and 23:00 from 29 December to
6 January, because the coverage rule would then exclude that day.

Reported for every model: flags on unchanged days, and flags on rule-missed days per kind, with counts and
denominators, by provider as well as in total. Failures are reported as prominently as passes.

## 8. Limits stated in advance

- 60 test days is small. Even 3 flags in 60 is compatible with a true rate of about 14% (95% interval, treating days as
  independent, which they are not fully).
- Three models are compared on the same test days, so the chosen one may look slightly better than it is.
- The changed days are artificial and were designed by the author, who knows both the features and the risk score.
  Passing shows that a model notices these changes. It is not a detection rate for real attackers.
- Some changes, such as other hours alone, are rated Low by the risk score on purpose. Flagging them adds context; it
  does not show that the risk score is wrong.
- Cloudflare accounts make one planned request a day, so they carry little information.
