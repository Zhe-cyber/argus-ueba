# W10 — One row per incident in the work queue

**Problem.** One incident could show as two rows: the rule alert (#162) and the daily risk score finding (#164)
for the same account on the same day. Both showed the same score, so they looked like duplicates.
The small grey text also still showed the internal origin name `baseline`.

**Change (display only).**
- A rule alert joins the risk score finding of the same account and day (MYT). The score finding leads the row.
- All other findings group as before: same account and same kind of finding.
- Origins show as "risk score", "rule alert", "ML", "observation" or "unverified".

**Not changed.** Scoring, severity, stored findings, API, triage counts. Each finding keeps its own number and status,
so closing one finding does not close the others in its row.

**Check.** `node --test scripts/tests/finding-groups.test.mjs` (also run in CI).
