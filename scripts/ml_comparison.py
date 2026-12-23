"""Compare three ML detectors on later live days, exactly as written in specs/W36-ml-comparison-rules.md.
OWNER-RUN, ONCE, on or after 8 January 2027. Inputs are read-only; results go to a fresh --out folder.

    python scripts/ml_comparison.py --db <events DB copy> --runs <scenario run records> --bundle <pinned v2 bundle> \
        --ticks <status dir> [--ticks ...] --ledger aws=<ledger.db> --ledger cloudflare=<cloudflare-ledger.db> --out <new folder>
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend import baseline_scorer as bs, live_ae  # noqa: E402
from scripts import live_eval_report as rules  # noqa: E402  coverage rule (L7 section 3, L7b), single source
from scripts.demo_scenario_live import SCENARIOS  # noqa: E402
from scripts.live_daily_method import empirical_threshold  # noqa: E402

TRAIN_END = date(2026, 11, 26)
CALIBRATION = (date(2026, 12, 29), date(2027, 1, 1))
TEST = (date(2027, 1, 2), date(2027, 1, 6))
EARLIEST_RUN = date(2027, 1, 8)
VALIDATION_SHARE, MIN_CALIBRATION, MIN_TEST, MIN_MISSED = 0.20, 20, 40, 10
KINDS = ('other_hours', 'burst', 'account_switch', 'new_actions')
REQUIRED_KIND = 'account_switch'  # the change closest to a stolen account
MODELS = ('z_score', 'isolation_forest', 'autoencoder')  # simplest first: the tie rule
REFERENCE = 'live_v2'
SPEC = 'specs/W36-ml-comparison-rules.md'


def now_utc():
    return datetime.now(timezone.utc)


# --- rows -------------------------------------------------------------------------------------------------

def split_training(rows):
    """Validation = the latest whole dates that together hold at least 20% of the rows; the rest is fit."""
    counts, dates, held = Counter(r['day'] for r in rows), set(), 0
    for day in sorted(counts, reverse=True):
        if held >= VALIDATION_SHARE * len(rows):
            break
        dates.add(day)
        held += counts[day]
    return ([r for r in rows if r['day'] not in dates], [r for r in rows if r['day'] in dates])


def collect(accounts, info, scenario_days, eligible):
    """Rows per part. eligible(key, day) -> (True/False, reasons), asked for calibration and test days only."""
    parts, excluded = {'training': [], 'calibration': [], 'test': []}, []
    for key in sorted(accounts):
        if info[key]['class'] != 'persona':
            continue
        days = live_ae.group(accounts[key])
        for day in sorted(days):
            part = ('training' if day <= TRAIN_END else 'calibration' if CALIBRATION[0] <= day <= CALIBRATION[1]
                    else 'test' if TEST[0] <= day <= TEST[1] else None)
            if part is None:
                continue
            why = ['scenario account-day'] if (key, day) in scenario_days else []
            if not why and part != 'training':
                ok, reasons = eligible(key, day)
                why = [] if ok else (reasons or ['not decided yet'])
            values = None if why else live_ae.features(days, day)
            if not why and values is None:
                why = ['Learning: fewer than 5 earlier active days']
            row = {'key': key, 'provider': info[key]['provider'], 'persona': info[key]['persona'], 'day': day}
            if why:
                excluded.append({**row, 'part': part, 'why': why})
            else:
                parts[part].append({**row, 'days': days, 'features': values['features']})
    return parts, excluded


def changed(kind, events, partner=None):
    """A changed copy of one day's (hour, source, action, resource) events; None when it cannot be made."""
    if kind == 'other_hours':
        return [((h + 12) % 24, s, a, r) for h, s, a, r in events]
    if kind == 'burst':
        return list(events) * 10
    if kind == 'account_switch':
        return list(partner) if partner else None
    hour, source, _, resource = events[0]
    return list(events) + [(hour, source, f'ArgusTestAction{i}', resource) for i in (1, 2, 3)]


def changed_rows(test):
    """Every eligible test day changed in the four fixed ways, with the frozen risk score's tier for the copy."""
    by = {(r['provider'], r['persona'], r['day']): r for r in test}
    out, skipped = [], 0
    for r in test:
        partner = by.get((r['provider'], f"persona-0{int(r['persona'][-1]) % 6 + 1}", r['day']))
        for kind in KINDS:
            events = changed(kind, r['days'][r['day']], partner and partner['days'][r['day']])
            if events is None:
                skipped += 1
                continue
            days = {**r['days'], r['day']: events}
            out.append({'kind': kind, 'provider': r['provider'], 'day': r['day'],
                        'features': live_ae.features(days, r['day'])['features'],
                        'tier': bs.score_day(days, r['day'])['tier']})
    return out, skipped


# --- models -----------------------------------------------------------------------------------------------

def fit_models(fit, validation):
    """{name: rows -> list of scores}. One configuration each; the same fit rows and scaler for all three."""
    from sklearn.ensemble import IsolationForest
    net, scaler, _ = live_ae.fit({'fit': fit, 'validation': validation})

    def z(rows):
        return (live_ae._matrix(rows) - np.asarray(scaler['mean'])) / np.asarray(scaler['scale'])
    forest = IsolationForest(n_estimators=200, random_state=42).fit(z(fit))
    return {'z_score': lambda rows: np.maximum(0.0, z(rows).max(axis=1)).tolist(),
            'isolation_forest': lambda rows: (-forest.score_samples(z(rows))).tolist(),
            'autoencoder': lambda rows: _errors(net, scaler, rows)}


def _errors(net, scaler, rows):
    return [s for s, _ in live_ae.reconstruction(net, scaler, [r['features'] for r in rows])]


# --- the pass rule ----------------------------------------------------------------------------------------

def tally(score, threshold, test, copies):
    def flags(rows):
        return sum(s > threshold for s in score(rows)) if rows else 0
    missed = [r for r in copies if r['tier'] == 'Low']
    kinds = {k: [r for r in missed if r['kind'] == k] for k in KINDS}
    return {'threshold': threshold, 'normal_days': len(test), 'normal_flagged': flags(test),
            'kinds': {k: {'rule_missed': len(v), 'flagged': flags(v)} for k, v in kinds.items()},
            'by_provider': {p: {'normal_days': len(n), 'normal_flagged': flags(n), 'rule_missed': len(m), 'flagged': flags(m)}
                            for p in live_ae.PROVIDERS
                            for n, m in [([r for r in test if r['provider'] == p], [r for r in missed if r['provider'] == p])]}}


def judge(result):
    quiet = result['normal_flagged'] * 20 <= result['normal_days']  # at most 5%
    good = [k for k, v in result['kinds'].items() if v['rule_missed'] >= MIN_MISSED and v['flagged'] * 2 >= v['rule_missed']]
    return {'quiet': quiet, 'useful_kinds': good, 'passed': quiet and len(good) >= 2 and REQUIRED_KIND in good,
            'rule_missed_flagged': sum(v['flagged'] for v in result['kinds'].values())}


def decide(results, n_calibration, n_test):
    if n_calibration < MIN_CALIBRATION or n_test < MIN_TEST:
        return 'inconclusive', None
    passed = [m for m in MODELS if results[m]['passed']]
    if not passed:
        return 'none passed', None
    return 'passed', max(passed, key=lambda m: (results[m]['rule_missed_flagged'], -MODELS.index(m)))


def compare(parts, bundle):
    fit, validation = split_training(parts['training'])
    if not fit or not validation or not parts['calibration'] or not parts['test']:
        raise rules.Refusal('fit, validation, calibration and test rows are all required')
    models = fit_models(fit, validation)
    copies, skipped = changed_rows(parts['test'])
    results = {}
    for name in MODELS:
        threshold = empirical_threshold(models[name](parts['calibration']))['threshold']
        results[name] = tally(models[name], threshold, parts['test'], copies)
    results[REFERENCE] = tally(lambda rows: _errors(bundle['model'], bundle['scaler'], rows), bundle['threshold'], parts['test'], copies)
    for r in results.values():
        r.update(judge(r))
    verdict, chosen = decide(results, len(parts['calibration']), len(parts['test']))
    return {'verdict': verdict, 'chosen': chosen, 'models': results,
            'rows': {'fit': len(fit), 'validation': len(validation), 'calibration': len(parts['calibration']), 'test': len(parts['test'])},
            'copies': len(copies), 'switches_skipped': skipped,
            'risk_score': {'normal_not_low': sum(bs.score_day(r['days'], r['day'])['tier'] != 'Low' for r in parts['test']),
                           'copies_by_kind_and_tier': {k: dict(Counter(c['tier'] for c in copies if c['kind'] == k)) for k in KINDS}}}


# --- inputs and output ------------------------------------------------------------------------------------

def scenario_account_days(runs, info):
    keys = defaultdict(list)
    for key, a in info.items():
        if a['class'] == 'persona':
            keys[(a['provider'], a['persona'])].append(key)
    return {(key, run['day']) for run in runs for p in live_ae.PROVIDERS
            if p == 'aws' or SCENARIOS[run['scenario']]['cloudflare'] for key in keys[(p, run['persona'])]}


def coverage(info, ticks, claims, now):
    planned = defaultdict(list)
    for c in claims:
        planned[(c['kind'], c['who'], str(c['day'])[:10])].append(c)
    kinds = {c['kind'] for c in claims}

    def eligible(key, day):
        provider, persona = info[key]['provider'], info[key]['persona']
        c1, c3 = rules.condition1(provider, day, ticks), rules.condition3(provider, day, ticks)
        c2 = rules.condition2(planned[(provider, persona, day.isoformat())], [], rules.day_end(day) + rules.DECIDE_AFTER,
                              None if provider in kinds else provider)
        status, why = rules.decide(c1, c2, c3, day, now)
        return status == 'evaluable', why
    return eligible


def markdown(r):
    lines = ['# ML comparison on later live days', '', f"Rules: `{SPEC}`. Verdict: **{r['verdict']}**"
             + (f" ({r['chosen']})" if r['chosen'] else '') + '.', '', 'Rows: ' + ', '.join(f'{k} {v}' for k, v in r['rows'].items()) + '.', '',
             '| Model | Unchanged days flagged | ' + ' | '.join(k.replace('_', ' ') for k in KINDS) + ' | Passed |', '|---' * 7 + '|']
    for name, m in r['models'].items():
        lines.append(f"| {name} | {m['normal_flagged']} of {m['normal_days']} | "
                     + ' | '.join(f"{v['flagged']} of {v['rule_missed']}" for v in m['kinds'].values())
                     + f" | {'reference only' if name == REFERENCE else 'yes' if m['passed'] else 'no'} |")
    lines += ['', 'The four middle columns count changed days that the risk score rated Low. They are artificial changes, not real',
              'attacks, so they are not a detection rate.', '', f"Excluded account-days: {len(r['excluded'])} (reasons in results.json)."]
    return '\n'.join(lines) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--db', required=True, type=Path)
    ap.add_argument('--runs', required=True, type=Path)
    ap.add_argument('--ticks', required=True, type=Path, action='append')
    ap.add_argument('--ledger', required=True, action='append', metavar='KIND=PATH')
    ap.add_argument('--bundle', type=Path, default=os.getenv('ARGUS_LIVE_AE_BUNDLE'))
    ap.add_argument('--out', required=True, type=Path)
    args = ap.parse_args(argv)
    now = now_utc()
    try:
        if rules.myt(now) < EARLIEST_RUN:
            raise rules.Refusal(f'the rules allow one run, on or after {EARLIEST_RUN.isoformat()}')
        if args.out.exists():
            raise rules.Refusal('the output folder exists; the comparison runs once')
        if args.bundle is None:
            raise rules.Refusal('--bundle (or ARGUS_LIVE_AE_BUNDLE) is required')
        ledgers = [tuple(x.split('=', 1)) for x in args.ledger]
        if any(len(x) != 2 or x[0] not in live_ae.PROVIDERS for x in ledgers):
            raise rules.Refusal('--ledger must be aws=PATH or cloudflare=PATH')
        if missing := [p.name for p in [args.db, args.runs, *args.ticks, *(Path(p) for _, p in ledgers)] if not p.exists()]:
            raise rules.Refusal('input not found: ' + ', '.join(missing))
        method, bundle = rules.verify_method(), live_ae.load(args.bundle)
        accounts, _ = rules.read_db(args.db)
        info, runs = rules.classify(accounts, set()), rules.read_runs(args.runs)
        if not runs:
            raise rules.Refusal('no scenario run records; scenario days could not be excluded from training')
        parts, excluded = collect(accounts, info, scenario_account_days(runs, info),
                                  coverage(info, rules.read_ticks(args.ticks), rules.read_ledgers(ledgers), now))
        result = compare(parts, bundle)
    except (rules.Refusal, live_ae.Refusal) as error:
        raise SystemExit(f'ml_comparison refused: {error}')
    result['excluded'] = [{'provider': e['provider'], 'persona': e['persona'], 'day': e['day'].isoformat(), 'part': e['part'],
                           'why': e['why']} for e in excluded]
    result['meta'] = {'rules': SPEC, 'rules_sha256': rules.sha_file(ROOT / SPEC), 'script_sha256': rules.sha_file(__file__),
                      'generated_at_utc': now.isoformat(), 'db_sha256': rules.sha_file(args.db), **method}
    args.out.mkdir(parents=True)
    (args.out / 'results.json').write_text(rules.scrub(json.dumps(rules.rounded(result), indent=2)), encoding='utf-8')
    (args.out / 'results.md').write_text(rules.scrub(markdown(result)), encoding='utf-8')
    print(markdown(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
