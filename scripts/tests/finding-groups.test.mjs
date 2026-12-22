import assert from 'node:assert/strict'
import test from 'node:test'
import { dayOf, groupFindings } from '../../workspace_next/frontend/lib/findingGroups.mjs'

const score = (id, user_id, day) => ({ id, user_id, origin: 'baseline', alert_type: 'baseline_risk', created_at: day + 'T15:59:59Z', details: { day } })
const rule = (id, user_id, timestamp, alert_type = 'anomalous_behavior') => ({ id, user_id, origin: 'rule', alert_type, created_at: timestamp, details: { timestamp } })
const ids = rows => groupFindings(rows).map(g => g.list.map(r => r.id))

test('a rule alert joins the score finding of the same account and day, and the score leads', () => {
  assert.deepEqual(ids([rule(162, 'p2', '2026-11-15T13:03:50Z'), score(164, 'p2', '2026-11-15')]), [[164, 162]])
})
test('another day or another account stays separate', () => {
  assert.deepEqual(ids([score(1, 'a', '2026-11-15'), rule(2, 'a', '2026-11-16T03:00:00Z'), rule(3, 'b', '2026-11-15T03:00:00Z')]), [[1], [2], [3]])
})
test('days are Malaysian calendar days', () => {
  assert.equal(dayOf(rule(1, 'a', '2026-11-15T16:30:00Z')), '2026-11-16')
})
test('nothing is lost and similar findings still group', () => {
  const rows = [score(1, 'a', '2026-11-15'), score(2, 'a', '2026-11-16'), rule(3, 'c', '2026-11-15T03:00:00Z'), rule(4, 'c', '2026-11-16T03:00:00Z')]
  assert.deepEqual(ids(rows), [[1, 2], [3, 4]])
})
