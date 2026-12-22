// One row per incident: a rule alert joins the daily risk score finding of the same account and day (MYT).
// Everything else keeps the older grouping (same account and same kind of finding). Display only; findings are unchanged.
export const ORIGIN = { baseline: 'risk score', rule: 'rule alert', model: 'ML', observation: 'observation', unverified: 'unverified' }

export function dayOf(row) {
  if (row.origin === 'baseline' && row.details?.day) return row.details.day
  const t = Date.parse(row.rule_event_time_utc || row.details?.timestamp || row.created_at)
  return Number.isFinite(t) ? new Date(t + 8 * 3600e3).toISOString().slice(0, 10) : ''
}

export function groupFindings(rows) {
  const scored = new Set(rows.filter(r => r.origin === 'baseline').map(r => r.user_id + '|' + dayOf(r)))
  const buckets = new Map()
  for (const row of rows) {
    const incident = row.origin === 'rule' && scored.has(row.user_id + '|' + dayOf(row))
    const key = row.user_id + '|' + (incident ? 'baseline_risk' : row.alert_type)
    buckets.set(key, [...(buckets.get(key) || []), row])
  }
  return [...buckets].map(([key, all]) => {
    // The score finding leads its group: it carries the reasons. Otherwise the incoming order (highest score first) stays.
    const list = [...all.filter(r => r.origin === 'baseline'), ...all.filter(r => r.origin !== 'baseline')]
    return { key, list, top: list[0], latest: list.reduce((a, b) => Date.parse(b.created_at) > Date.parse(a.created_at) ? b : a).created_at }
  })
}
