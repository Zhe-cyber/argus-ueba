# Spec: W9-multiregion-collection — watch the server's own region, collect more often, make Entra ID ready

**Branch:** `w9-multiregion-collection` · **Written:** 2026-12-23

## Goal
CloudTrail write events and sign-ins in ap-southeast-1 reach Argus through the existing queue; GitHub and Cloudflare are
polled every 10 minutes; Entra ID can be switched on from the ops config.

## Non-goals
No change to scoring, features, weights or `baseline_method_v1_2.json`. No new scored signal (IP, country, region).
Read-only calls outside us-east-1 are not forwarded.

## Approach
1. `infra/aws-live.json`: multi-region trail; queue retention 3 -> 14 days (a longer outage no longer loses events).
2. `infra/aws-forward-region.json`: per-region EventBridge rule -> us-east-1 default bus -> existing rule and queue.
3. `ops_collect.py`: a pass that failed only because the ingest API was still starting is retried on the next pass.
4. `ops_collect.py`: optional `entra` provider, off by default; secret in `/etc/argus/secrets/entra-client-secret` (0600).

5. Visible website and notification text says "risk score", not "baseline" (supervisor's terminology). Internal names, stored
   titles and the frozen method file keep theirs; `display()` maps old titles.

## Acceptance checks
- [ ] Full test suite: 0 failures (`DATABASE_URL=sqlite-local`)
- [ ] Both templates pass `aws cloudformation validate-template`
- [ ] After deployment, one Singapore write event (for example `StartSession`) appears in the workspace

## Risk notes
- Wider coverage makes administrators' Singapore actions look "new", so their scores can rise at first. That is a coverage
  change, not suspicious behaviour. Record the deployment date.
- Cross-region forwarding is confirmed only by the third acceptance check.
