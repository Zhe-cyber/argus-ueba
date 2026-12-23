"""specs/W36 on made-up data only: rows, changed copies, pass rule, dates and one end-to-end run."""
from datetime import date, datetime, timedelta, timezone
import json
import random
import sqlite3

import pytest

pytest.importorskip('torch')
pytest.importorskip('sklearn')

from backend import event_store as store, live_ae
from backend.tests.live_ae_fixture import make_bundle
from scripts import live_eval_report as rules, ml_comparison as ml

ACCOUNT, STACK = '1' * 12, 'argus-lab'  # synthetic scope
MYT = timezone(timedelta(hours=8))
COLS = ('"user",timestamp,source,action,resource,ip_address,metadata,ingested_at,event_id,source_account_id,'
        'account_key,account_label,account_kind')


def span(a, b):
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


DAYS = span(date(2026, 10, 25), date(2026, 11, 26)) + span(date(2026, 12, 24), date(2027, 1, 6))


def stored():
    rng, out = random.Random(1), []
    for d in DAYS:
        for n in range(1, 7):
            p = f'persona-0{n}'
            arn = json.dumps({'userIdentity': {'arn': f'arn:aws:sts::{ACCOUNT}:assumed-role/{STACK}-{p}/session'}})
            for i in range(rng.randint(1, 5)):
                ts = f'{d}T{rng.randint(1, 8):02d}:{i:02d}:00Z'
                out.append((p, ts, 'aws_cloudtrail', 'GetObject', f'{STACK}-b{n}', '', arn, ts, f'a{d}{n}{i}', ACCOUNT,
                            f'aws{n}', f'{STACK}-{p}', 'role'))
            ts = f'{d}T0{rng.randint(2, 5)}:30:00Z'
            out.append((p, ts, 'cloudflare_access', 'GET', f'h.workers.dev/workloads/{p}/x', '', '{}', ts, f'c{d}{n}',
                        'cf', f'cf{n}', f'token {p}', 'service_token'))
    return out


@pytest.fixture
def argv(tmp_path, monkeypatch):
    db = tmp_path / 'copy.db'
    saved, store.DB_PATH = store.DB_PATH, db
    try:
        store.init_db()
    finally:
        store.DB_PATH = saved
    with sqlite3.connect(db) as con:
        con.executemany(f'INSERT INTO events ({COLS}) VALUES ({",".join("?" * 13)})', stored())
    monkeypatch.setattr(live_ae, 'EXPECTED_MANIFEST_SHA256', make_bundle(tmp_path / 'bundle'))
    (tmp_path / 'runs').mkdir()
    (tmp_path / 'runs' / 'run-S1.json').write_text(json.dumps(
        {'scenario': 'S1', 'persona': 'persona-02', 'started_utc': '2026-11-15T13:00:00+00:00', 'calls': []}))
    (tmp_path / 'ticks').mkdir()
    for d in DAYS[-9:]:
        start, lines = datetime(d.year, d.month, d.day, tzinfo=MYT), []
        for k in range(288):
            at = start + timedelta(minutes=5 * k)
            down = d == date(2027, 1, 3) and at.hour == 13  # one hour without Cloudflare collection
            for p in ('aws', 'cloudflare'):
                if not (down and p == 'cloudflare'):
                    lines.append(json.dumps({'at_utc': at.isoformat(), 'phases': {p: {'ok': True, 'exit_code': 0, 'received': 1}}}))
        (tmp_path / 'ticks' / f'{d}-ticks.jsonl').write_text('\n'.join(lines))
    for kind, when in (('aws', 'observed_at'), ('cloudflare', 'verified_at')):
        with sqlite3.connect(tmp_path / f'{kind}.db') as con:
            con.execute(f'CREATE TABLE actions (day TEXT, persona TEXT, status TEXT, {when} TEXT)')
            con.executemany('INSERT INTO actions VALUES (?,?,?,?)', [
                (d.isoformat(), f'persona-0{n}', 'provider_verified', f'{d}T09:00:00+00:00') for d in DAYS[-9:] for n in range(1, 7)])
    monkeypatch.setattr(ml, 'now_utc', lambda: datetime(2027, 1, 8, 1, tzinfo=timezone.utc))
    return ['--db', str(db), '--runs', str(tmp_path / 'runs'), '--ticks', str(tmp_path / 'ticks'), '--bundle', str(tmp_path / 'bundle'),
            '--ledger', f'aws={tmp_path / "aws.db"}', '--ledger', f'cloudflare={tmp_path / "cloudflare.db"}', '--out', str(tmp_path / 'out')]


def test_end_to_end(argv, tmp_path):
    assert ml.main(argv) == 0
    text = (tmp_path / 'out' / 'results.json').read_text()
    r = json.loads(text)
    assert ACCOUNT not in text
    assert r['rows']['calibration'] == 48 and r['rows']['test'] == 54  # 60 minus the six Cloudflare days with a gap
    assert set(r['models']) == {*ml.MODELS, ml.REFERENCE}
    gaps = [e for e in r['excluded'] if e['part'] == 'test']
    assert len(gaps) == 6 and all(e['provider'] == 'cloudflare' and e['day'] == '2027-01-03' for e in gaps)
    assert sum('scenario account-day' in e['why'] for e in r['excluded']) == 2  # S1: the AWS role and the Cloudflare token
    assert r['copies'] == 4 * 54 and r['switches_skipped'] == 0
    with pytest.raises(SystemExit, match='runs once'):
        ml.main(argv)


def test_refuses_an_early_run_before_reading_anything(argv, monkeypatch):
    monkeypatch.setattr(ml, 'now_utc', lambda: datetime(2027, 1, 7, 15, 59, tzinfo=timezone.utc))
    monkeypatch.setattr(rules, 'read_db', lambda *_: pytest.fail('data was read'))
    with pytest.raises(SystemExit, match='2027-01-08'):
        ml.main(argv)


def test_validation_is_the_latest_whole_dates():
    rows = [{'day': date(2026, 11, d)} for d in range(1, 11) for _ in range(3)]
    fit, validation = ml.split_training(rows)
    assert {r['day'].day for r in validation} == {9, 10} and len(fit) == 24


def test_changed_copies():
    day = [(9, 's', 'a', 'r'), (23, 's', 'b', 'q')]
    assert [e[0] for e in ml.changed('other_hours', day)] == [21, 11]
    assert len(ml.changed('burst', day)) == 20
    assert ml.changed('account_switch', day, [(1, 's', 'c', 'z')]) == [(1, 's', 'c', 'z')]
    assert ml.changed('account_switch', day) is None
    assert [e[2] for e in ml.changed('new_actions', day)] == ['a', 'b', 'ArgusTestAction1', 'ArgusTestAction2', 'ArgusTestAction3']
    assert day == [(9, 's', 'a', 'r'), (23, 's', 'b', 'q')]


def result(normal, *kinds, days=60):
    r = {'normal_days': days, 'normal_flagged': normal,
         'kinds': {k: {'rule_missed': n, 'flagged': f} for k, (f, n) in zip(ml.KINDS, kinds)}}
    return {**r, **ml.judge(r)}


def test_pass_rule_boundaries():
    assert result(3, (5, 10), (0, 10), (5, 10), (0, 10))['passed']
    assert not result(0, (10, 10), (10, 10), (4, 10), (10, 10))['passed']  # account switch is required
    assert not result(4, (10, 10), (10, 10), (10, 10), (10, 10))['passed']  # 4 of 60 is over 5%
    assert not result(0, (4, 10), (0, 10), (5, 10), (0, 10))['passed']  # only one kind reaches half
    assert not result(0, (9, 9), (0, 10), (10, 10), (9, 9))['passed']  # kinds with under 10 missed days do not count


def test_choice_tie_and_inconclusive():
    good, better, bad = result(0, *[(5, 10)] * 4), result(0, *[(6, 10)] * 4), result(9, *[(10, 10)] * 4)
    assert ml.decide(dict(zip(ml.MODELS, (good, good, better))), 48, 60) == ('passed', 'autoencoder')
    assert ml.decide(dict(zip(ml.MODELS, (good, good, bad))), 48, 60) == ('passed', 'z_score')
    assert ml.decide(dict(zip(ml.MODELS, (bad, bad, bad))), 48, 60) == ('none passed', None)
    assert ml.decide(dict(zip(ml.MODELS, (good, good, good))), 48, 39) == ('inconclusive', None)
    assert ml.decide(dict(zip(ml.MODELS, (good, good, good))), 19, 60) == ('inconclusive', None)
