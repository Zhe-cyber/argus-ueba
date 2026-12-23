// One verdict from two detectors: the rule-based risk score and the ML anomaly detector.
// Display only: it never changes a score, a tier, a finding or an alert.
export function mlLevel(ml) {
  if (ml?.status !== 'scored') return null
  return ml.flagged ? (ml.flagged_secondary ? 'Very unusual' : 'Unusual') : 'Normal'
}

// ruleAlert: the finding on screen is itself a single-event rule alert, so it is never called normal.
export function verdict(tier, level, ruleAlert = false) {
  const rules = tier === 'Medium' || tier === 'High', ml = level === 'Unusual' || level === 'Very unusual'
  if (ruleAlert && !rules) return { label: 'Rule finding', text: `A rule alert was raised, but ${tier === 'Low' ? 'the risk score for the whole day is Low' : 'this account is still learning, so there is no risk score yet'}.${ml ? ' The ML model also sees an unusual day.' : ''}` }
  if (tier === 'Learning' || !tier) return { label: 'Still learning', text: 'This account needs 5 active days before either detector can judge it.' }
  if (rules && ml) return { label: 'Flagged by both', text: 'The rules and the ML model both see an unusual day. Review this first.' }
  if (rules) return { label: 'Rule finding', text: level ? 'The rules flagged this day; the ML model sees it as normal.' : 'The rules flagged this day; there is no ML result for it.' }
  if (ml) return { label: 'ML watch list', text: 'The ML model sees an unusual day, but the risk score is Low. This does not raise an alert.' }
  return { label: 'Normal', text: level ? 'Neither detector sees an unusual day.' : 'The risk score is Low; there is no ML result for this day.' }
}
