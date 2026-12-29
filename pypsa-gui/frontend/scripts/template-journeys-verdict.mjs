/** The journeys' verdict check for the Results card.
 *
 * A template's verdict gives its hours per year, or says that there is no goal.
 * Six templates have a verdict that rests on assumed failure data
 * (ASSUMED-RANGE-1); each of them must show its own sentence, word for word.
 * Only the simulated hours, the period of a staged plan and the list of machines
 * counted as whole units (`{units}`) may differ, and the hours must fit the
 * sentence: "not reached" needs more than the goal in the good case, "not
 * decided" the goal between the two cases. Returns null when the text passes,
 * else the message the step asserts with. */
const GOAL_H = 3
const PERIOD = ', in the {year} period'
const missed = (hours, end = '') => ({
  text: `Not reached, even in the good case of the assumed failure data. Shortfall: ${hours}, for a goal of 3 h a year${end}.`,
  fits: ({ good, bad = Infinity, mean = good }) => good > GOAL_H && good <= mean && mean <= bad,
})
const open = (reason, period = '') => ({
  text: `Not decided. ${reason} Shortfall: {good} h a year in the good case, {bad} in the bad case${period}, for a goal of 3 h a year{units}.`,
  fits: ({ good, bad }) => good <= GOAL_H && bad > GOAL_H,
})
const BETWEEN = '{mean} h a year ({good} in the good case, {bad} in the bad case)'
const FEEDER = 'It depends on “hospital_feeder”: in the good case the goal is reached, in the bad case it is missed. Enter its failure rate and repair time.'
const ON_ASSUMED_DATA = {
  eh_datacenter: missed(BETWEEN, '{units}'),
  eh_datacenter_staged: missed(BETWEEN + PERIOD, '{units}'),
  eh_site: open('The app could not tell which machine decides. Enter the failure rates and repair times you know.', PERIOD),
  eh_microgrid: open(`${FEEDER} That alone doesn't settle it: “pv_plant”, “wind_turbines”, “diesel_1”, “diesel_2”, “diesel_3” and 2 more matter too.`),
  eh_microgrid_staged: open(`${FEEDER} That alone may not settle it.`, PERIOD),
  eh_concentrator_staged: missed(`{good} h a year even in the good case${PERIOD}`),
}
const UNITS = String.raw`, if [^.]*(?:\.\d[^.]*)* \(assumed\)`
const HOURS_OR_NO_GOAL = /\d+(\.\d+)? h\/yr|No reliability goal is set|No reliability verdict for this site type/

/** The hours in `verdict` when it is `text` word for word, else null. */
function hoursIn(text, verdict) {
  const pattern = text.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace('{units}', () => UNITS)
    .replace('{year}', '\\d{4}').replace(/\{([a-z]+)\}/g, '(?<$1>\\d+(?:\\.\\d+)?)')
  const found = new RegExp(`^${pattern}$`).exec(verdict)
  return found && Object.fromEntries(Object.entries(found.groups).map(([k, v]) => [k, Number(v)]))
}

export function verdictProblem(templateId, verdict) {
  const expected = ON_ASSUMED_DATA[templateId]
  if (!expected) return HOURS_OR_NO_GOAL.test(verdict) ? null : `verdict is neither a goal result nor the no-goal notice: ${verdict}`
  const hours = hoursIn(expected.text, verdict.trim())
  if (!hours) return `verdict is not this template's sentence "${expected.text}": ${verdict}`
  return expected.fits(hours) ? null : `the hours don't fit the verdict: ${verdict}`
}
