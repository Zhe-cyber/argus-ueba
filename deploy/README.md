# Argus on one AWS server (R3 owner runbook)

Everything below that touches AWS, Cloudflare, GitHub or the laptop is **owner-run**. Nothing in this folder
contains an account id, address, e-mail or credential: replace every `<PLACEHOLDER>` yourself.

Shape: one EC2 instance (t3.small, 2 GB, Ubuntu 24.04, ap-southeast-1, 20 GB gp3), no inbound ports, shell via SSM
Session Manager, `cloudflared` as the only way in, one systemd unit running `scripts/argus_supervisor.py`
(ingest API 8013, collector, personas, mirror, workspace API 8017, notifier, web UI 3013, all on 127.0.0.1).
Cost: about US$15-20 per month for the t3.small, 20 GB gp3 and snapshots, before any free-tier credit.

| File | Purpose |
|---|---|
| `argus.service` | systemd unit; starts only when `/var/lib/argus/CUTOVER_OK` exists (the single-consumer gate) |
| `cloudflared-config.example.yml` | `/api/*` -> 8017, everything else -> 3013, last rule 404; 8013 is never routed |
| `ops.linux.example.json` | `/etc/argus/ops.json`, Linux paths, AWS `profile: null` (instance role) |
| `iam-collector-readonly-policy.json` | laptop poller user `argus-readonly` only: `cloudtrail:LookupEvents` (Resource `*` is required by that API) |
| `iam-instance-policy.json` | instance role: receive/delete/get-attributes on the one queue, read ONE migration pack prefix (`migrate/<PACK_ID>/*`); no `sts:AssumeRole` (option A) |
| `persona-trust-statement.json` | **option B only (not used under option A)**: statement to ADD to each persona role's trust policy |
| `system-accounts.example.json` | labels the instance role as monitoring infrastructure |
| `../backend/requirements-ops.lock.txt` | pinned install set (versions of the laptop venv, Python 3.14) |
| `../scripts/cloud_migrate.py` | `pack` / `verify` for the stores |

## Two things the code does for the cloud path (read this first)

1. **`/api` prefix.** `cloudflared` cannot rewrite paths, and the workspace API's routes (`/workspace/...`, `/cases/...`,
   `/auth/...`) collide with UI page names (`/workspace`, `/cases`). So the unit sets `ARGUS_API_PREFIX=/api` and the
   workspace API strips that prefix itself, and the UI is built with `NEXT_PUBLIC_API_URL=https://argus.<DOMAIN>/api`
   (not the bare hostname). Same origin, no CORS, one Access cookie.
2. **`ARGUS_COOKIE_SECURE=1`** (set in the unit) makes the session cookie `Secure; HttpOnly; SameSite=Strict`.

## Steps, in order

The step-by-step owner procedure (commands, checks, rollback per step) is the **go-live runbook**
(Phases 0-7; kept with the owner, outside this repository). This file keeps the design rules the runbook relies on:

- **Release first.** The server runs the tag `v1.0-fyp` (public repo: `git clone --branch v1.0-fyp <REPO_URL>` over https,
  no credential is needed or created). Not a feature branch.
- **Server commands run as `argus` with an explicit working directory** (the Session Manager shell is `ssm-user`, which
  cannot enter `/opt/argus`): `sudo -u argus env -C /opt/argus/app DATABASE_URL=sqlite-local /opt/argus/venv/bin/python ...`
  or `sudo -u argus bash -c 'cd <dir> && ...'`. Secret files are created with `umask 077` (mode 0600; the loader refuses
  anything else).
- **Access first, then tunnel.** Create the Cloudflare Access application for `argus.<DOMAIN>` and its allow policy
  (owner and supervisor e-mails, one-time PIN), copy its **AUD tag** and your **team name** into the config's
  `originRequest.access` blocks (both routes), and only then create the tunnel. Do **not** list the new Access application's
  id in `providers.cloudflare.app_ids`.
- **Single consumer.** The laptop collector is retired and drained (`scripts/retire_pilot_tasks.ps1 -Apply`, then the
  drain check `scripts/ops_cutover_check.py`, fed as in runbook 5.1). Then the pack is built on the laptop (runbook 5.2:
  `cloud_migrate.py pack`, one `pack.tar.gz` object plus a sha256 file in the private bucket under `migrate/<PACK_ID>/`),
  downloaded and verified on the server, and the stores are installed to the paths in `/etc/argus/ops.json`
  (`events.db` -> `live_state_dir`, `preview.db` and `side/*` -> workspace dir, `auth/*`, `ledger/` -> `personas.ledger_dir`,
  `ticks/` -> `<status_dir>/ticks`, `bundle/` -> `/var/lib/argus/bundle/<bundle folder>`). `verify --pack ... --config
  /etc/argus/ops.json --bundle ...` must exit 0 **before** the instance label is merged into `system-accounts.json`
  (runbook 6.3) because the label file is created on the server. Do not copy `workspace-copy.json`: the supervisor writes it.
- **Fence the laptop at AWS (owner, console)** after the drain check and before `CUTOVER_OK`: remove the laptop collector
  identity's permission to read the queue (detach its policy, or add an explicit Deny on `sqs:ReceiveMessage` and
  `sqs:DeleteMessage` for `<QUEUE_NAME>`, or deactivate its access key `<LAPTOP_COLLECTOR_KEY_ID>`). Prove it with ONE receive
  attempt using the laptop profile: it must fail with access denied. Do not continue if it succeeds.
- **Only then:** `sudo touch /var/lib/argus/CUTOVER_OK && sudo systemctl enable --now argus`. **`CUTOVER_OK` is a local
  guard on this host only; it cannot stop another host. Exclusive queue ownership is enforced by the AWS permission above,
  not by the file.** The laptop collector must never run again unless you roll back.
- **Score and method check on the server (owner-run, no agent):** the stored method hash is `4a44bb16...` (runbook 6.4) and
  `pytest backend/tests/test_baseline_reference_v1_2.py backend/tests/test_live_ae.py` passes on the server (runbook 6.5).
- After cutover remove the S3 read statement (`ReadTheMigrationPackOnly`) from the instance role and delete the pack.

**Fallback (no all-or-nothing):** if the server is not READY by the cut line set in the runbook (planned `20 Dec 18:00 MYT`),
run the Windows path instead (`docs/OPS_CONTINUITY.md` step 6, `scripts/install_ops_tasks.ps1`). A long collection gap
loses events (SQS retention, 24 h provider fetch windows), so do not leave the laptop collector off for days.

### Proof (one to two days after cutover)

The proof is the L7 coverage rule itself: every persona call claimed in the new ledger is provider-confirmed in the
server's store (`scripts/live_eval_report.py`, coverage section). Also check `minutes_since_last_ok` in
`/var/lib/argus/ops/ops-status.json`.

### Rollback at any time

`sudo systemctl disable --now argus && sudo rm /var/lib/argus/CUTOVER_OK`; wait until no collector process is left
(`pgrep -f ops_collect`). **Getting the stores back to the laptop** (the instance role is `GetObject`-only, SSM cannot
copy files): add a temporary inline statement `s3:PutObject` on `arn:aws:s3:::<MIGRATION_BUCKET>/export/<EXPORT_ID>/*` to the
instance role, run `cloud_migrate.py pack` with `/etc/argus/ops.json` on the server, `tar` it and `aws s3 cp` it up as one
object, download it on the laptop with your admin profile, `verify`, then **remove the statement again** (runbook 6.10 has
the exact commands). Only after the server unit is disabled and the collector is gone, re-enable the laptop collector's
queue permission (reverse of the fence: re-attach the policy / remove the Deny / reactivate the key), then take the
Windows path. Never re-enable the laptop's access while `argus` can still run on the server. There is only ever one consumer.

## Open questions (found while implementing; none silently resolved)

1. **Persona executor needs the runner IAM user, not the instance role.** `scripts/run_persona_history.execute` refuses to
   run unless `sts:GetCallerIdentity` is exactly `user/argus-lab/<stack>-runner`, and it calls CloudTrail with that identity.
   With `aws_profile: null` (instance role) every persona tick would stop with "Require exact non-root lab runner". I did not
   weaken that check (pinned persona mechanics). Shipped default: the runner's keys stay on the server in
   `/etc/argus/secrets/aws-credentials` (profile `argus-simulator`, mode 0600, `AWS_SHARED_CREDENTIALS_FILE` in the unit).
   That is the one long-lived key left on disk; the persona-role trust statement is not used.
   Owner decision: option A (keep this). Option B would be: authorise a reviewed change that also accepts the instance role's assumed-role ARN
   (needs `cloudtrail:GetTrailStatus` / `GetEventSelectors` added to the instance policy).
2. **GitHub collector admin check.** `collect_github` requires the token's user to own the repo or have `permissions.admin`.
   A fine-grained read-only token of the repo owner should satisfy "owner", but this is not tested here. If it fails
   (`CollectionError`, shown in `ops-status.json`) the escalation trigger "token scope wider than read-only" applies.
3. **Collector and cloud-side Cloudflare token.** `scripts/setup_cloudflare.load_token` is Windows DPAPI only (and a pinned
   pilot file, not edited). The cloud path reads `cloudflare-api-token` from `/etc/argus/secrets` instead (`collect_live.py`).
4. **Silent-failure fix.** On Linux `local_pilot.lock` raised ImportError (msvcrt) inside a loop that swallows exceptions, so
   the collector and persona loops would have idled with no error. Both now use `scripts/linux_compat.lock` (fcntl). `local_pilot.py`
   itself is untouched (its file hash is pinned by the pilot).
5. **SSM permissions** are attached as `AmazonSSMManagedInstanceCore` (cannot be resource-scoped), so the inline policy file has no `*`.
   The extra `s3:GetObject` on `migrate/<PACK_ID>/*` is for the pack download; remove the statement after cutover (runbook 6.9).
6. **CloudFormation drift.** The persona roles belong to stack `argus-ueba-actors`; editing a trust policy in the console makes
   the stack drift. Do not run a stack update that rewrites the roles without adding the same statement to the template.
7. **Instance-role CloudTrail label.** `system-accounts.json` marks the role's own activity as infrastructure (display context,
   as for the existing service principals). It does not remove those events from scoring; they were never persona accounts, and
   the baseline/AE treat them as any other account. The label must equal the role name.
8. **Linux-only branches** (fcntl lock, 0600 secret check) are covered by tests that skip on Windows; the new `linux-ops` CI job
   runs them on ubuntu (Python 3.14, from the lock). The 3.14 CPU-torch wheel on Linux is verified only by that job.
9. **Credentials share one Unix user (residual risk, accepted for the competition).** The supervisor now passes the AWS,
   GitHub and Cloudflare variables only to the collector and persona children, but all children run as the same `argus`
   user, so a compromised web process could still read the 0600 files in `/etc/argus/secrets/` and the `github.env` the unit
   loads. The proper fix (separate `argus-web` user/unit, short-lived runner credentials) is post-competition work.
10. **Sessions** are in memory: a restart signs analysts out (accepted, separate task).

### What `scripts/local_pilot.py tick` does that the cloud path replaces, and what it loses

The laptop collector today is `local_pilot.py tick` (V3 harness, Argus-Pilot-Collect every 5 min, ingest on 8013). The l15
`argus_supervisor.py` + `ops_collect.py` + `ops_personas.py` cover the same phases: AWS SQS (`ops_collect` aws), AWS personas and
their provider confirmation (`ops_personas.run_aws` -> `history.execute` / `history.audit`), GitHub (`gh` events, same revisions
archive), Cloudflare Access log, and the Cloudflare persona requests with ray-id confirmation. Lost on the server: the pilot's
dated reserved executors (`run_reserved_study.py` for 14-15 Nov) and its V3 pin checks, which end before 17 Nov; and `gh`/DPAPI
logins, which become `GH_TOKEN` and `/etc/argus/secrets` files (open questions 2, 3).

## Security notes for go-live (E1, 17 Dec 2026)

### AI suggestions are off by default on the server
`workspace_next/ai_assist.py` is only reachable when `ARGUS_AI_SUGGEST=1` is in the workspace API's environment. Without it:
the provider key file (`ARGUS_LLM_ENV`) is never read, `POST /workspace/findings/{id}/ai-suggestion` answers 503 "disabled"
before any finding lookup or LLM call, `GET /workspace/status` reports `ai_suggest: false` and the UI renders no AI card.
`argus.service` does not set the flag and the supervisor strips cloud credentials from the web children, so the server stays
off. The laptop demo (`start_demo.ps1`) sets the flag explicitly. Never put an LLM key in `/etc/argus/secrets` for the server, and no `.env` in `/opt/argus/app` (`backend/config.py` loads `<repo>/.env` when one exists).

### Audit of what reaches the LLM prompt (no behaviour changed beyond the flag)
- **Coverage.** The prompt holds the finding title, source label, day, score/tier, the signal breakdown (numbers from fixed
  weights) and the fact strings. `mask()` replaces e-mail addresses, 12-digit account ids, IPv4 addresses, UUIDs and 32+ hex
  ids. It does NOT mask role/user names, action names (`ListObjects`), resource/bucket/repo names, IPv6, access-key ids or
  free text, so those names are sent to the provider (Gemini/DeepSeek/Groq) when the flag is on. Accepted for the laptop demo.
- **Injection.** Account labels, resource names and action names come from provider logs and are inserted verbatim (after
  masking) into the prompt. Someone able to name an S3 object, GitHub repo or IAM role can plant instruction-like text
  in a fact string. Risk is low-impact: the prompt tells the model to use only the given facts, the output is plain text shown
  to a signed-in analyst, and there is no tool use.
- **Actions.** Model output cannot trigger anything: `suggest()` only returns `{text, model}`; it is rendered as text (bold
  markup only, no HTML), and never writes a score, tier, status or case. The worst case is misleading advice to the analyst
  (e.g. a planted "Suggested status: False positive").
- **Recommendation (not done).** Keep it off on the server. If it is ever enabled for others: wrap facts in a delimited
  block with "data, not instructions", strip control characters and cap each fact at ~200 chars, mask role/bucket names, and
  show the model's text with a "may be influenced by log content" label.

### Least-privilege IAM, checked against the code
Calls actually made (grep of `boto3` use in `scripts/` and `backend/`):
- Server collector `scripts/collect_live.py` (`collect_aws`): `sts:GetCallerIdentity` (needs no IAM permission),
  `sqs:GetQueueAttributes`, `sqs:ReceiveMessage`, `sqs:DeleteMessage`, all on the one queue. Matches `iam-instance-policy.json`.
  No `sqs:GetQueueUrl` (queue URL comes from ops.json) and no other service.
- Persona runner (`run_persona_history.py`, runner keys, option A) and the simulation scripts use their own IAM user, not the
  instance role. Not covered by this file by design.
- Laptop poller `scripts/aws_live_ingest.py` (user `argus-readonly`): `cloudtrail:LookupEvents` only
  (`deploy/iam-collector-readonly-policy.json`; `Resource: "*"` is required by that API). `sts:GetCallerIdentity` needs no permission.
- Legacy `scripts/local_pilot.py` (profile `argus-collector`: `sqs:GetQueueUrl` + the three above) is retired at cutover.
- Migration: use a single archive object (`pack.tar.gz`) so `s3:GetObject` on `migrate/<PACK_ID>/*` is enough.
  `aws s3 cp --recursive` / `aws s3 ls` would additionally need `s3:ListBucket`, which the policy intentionally does not grant.
