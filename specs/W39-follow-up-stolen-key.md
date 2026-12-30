# W39 — Follow-up test of the stolen-key scenario (F1)

Written 30 December 2026 (MYT), before the test. The rules count from the commit pushed to GitHub, which
must happen **before 7 January 2027**. After that nothing here changes; a needed change becomes
version 2, and both versions are reported.

## 1. Why a follow-up

The original scenario S1 stays reported as a **miss** (`specs/L7-live-evaluation-rules.md`). This test does not replace
it, repeat it under L7, or change any count from it.

S1 has no valid result for the full behaviour: the first run scored 87 High but the laptop slept (93-minute collection
gap), the one allowed repeat stopped after 6 calls on a network timeout, and an extra full run on 17 November scored
15 Low because the first run was already in the account's 28-day history. Since then the collector moved to a cloud
server, and the November runs left the 28-day window.

> Question: with complete logs and a history without the attack, does the live system rate the S1 behaviour High?

## 2. The test

| Item | Fixed value |
|---|---|
| Account | persona-02, AWS role only |
| Behaviour | the same 35 S3 calls as S1, in the same order, 2 seconds apart |
| When | 7 January 2027, 21:00–22:00 MYT; if no S3 call could be sent that evening, 8 or 9 January, same hours |
| Method | risk score v1.2, unchanged (`config/baseline_method_v1_2.json`) |
| Expected | **High** (60 or more) for the persona-02 AWS account-day |

Command: `scripts/demo_scenario_live.py --scenario F1 --live --confirm persona-02`.

Differences from S1, all disclosed: no Cloudflare calls, because the expected tier is about the AWS account; and up to
two automatic retries per AWS call, because a timeout ended the S1 repeat. A retried call may be logged twice.

It cannot run earlier: persona-02 is in the ML comparison, whose rules (`specs/W36-ml-comparison-rules.md`) forbid
scenarios on these accounts until 6 January.

## 3. When it counts

The result counts only if all of these hold, decided 24 hours after the day ends:

1. All 35 calls were sent.
2. The day passes the coverage rule in L7 §3, as clarified in `specs/L7b-coverage-clarification.md`.
3. The account had at least 5 active days in the previous 28.

**One run, no repeat.** A repeat would be scored against a history that already holds the first run. A start that sends
no S3 call is not a run and may be started again.

## 4. What is reported

Whatever happens, beside the original S1 miss and labelled "follow-up test":

- counts and High: matched; counts and not High: a second miss;
- does not count: inconclusive, with the reason and the score shown;
- the points of each signal, and when the finding first appeared.

## 5. Limits stated in advance

The author designed the behaviour with knowledge of the score, and has already seen it score 87. So this checks that the
live system does what it was designed to do when the logs are complete. It is one scripted run on a lab account, not a
detection rate. It does not fix profile poisoning: after this run, the same behaviour would again look familiar.
