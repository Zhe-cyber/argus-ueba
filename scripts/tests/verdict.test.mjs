import assert from 'node:assert/strict'
import test from 'node:test'
import { mlLevel, verdict } from '../../workspace_next/frontend/lib/verdict.mjs'

test('ML levels come from the two stored thresholds', () => {
  assert.equal(mlLevel({ status: 'scored', flagged: false, flagged_secondary: false }), 'Normal')
  assert.equal(mlLevel({ status: 'scored', flagged: true, flagged_secondary: false }), 'Unusual')
  assert.equal(mlLevel({ status: 'scored', flagged: true, flagged_secondary: null }), 'Unusual')
  assert.equal(mlLevel({ status: 'scored', flagged: true, flagged_secondary: true }), 'Very unusual')
  for (const ml of [null, { status: 'not_applicable' }, { status: 'not_scored' }, { status: 'unavailable' }]) assert.equal(mlLevel(ml), null)
})
test('every combination has one verdict', () => {
  const table = { High: ['Rule finding', 'Rule finding', 'Flagged by both', 'Flagged by both'], Medium: ['Rule finding', 'Rule finding', 'Flagged by both', 'Flagged by both'],
    Low: ['Normal', 'Normal', 'ML watch list', 'ML watch list'], Learning: Array(4).fill('Still learning') }
  for (const [tier, labels] of Object.entries(table)) assert.deepEqual([null, 'Normal', 'Unusual', 'Very unusual'].map(l => verdict(tier, l).label), labels)
})
test('an open rule alert is never called normal', () => {
  for (const tier of ['Low', 'Learning', undefined]) for (const level of [null, 'Normal', 'Unusual']) assert.equal(verdict(tier, level, true).label, 'Rule finding')
  assert.equal(verdict('High', 'Unusual', true).label, 'Flagged by both')
})
test('a missing ML result is never described as normal ML', () => {
  assert.match(verdict('Low', null).text, /no ML result/)
  assert.match(verdict('High', null).text, /no ML result/)
})
