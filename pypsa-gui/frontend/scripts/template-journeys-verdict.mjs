/** The journeys' verdict check for the Results card.
 *
 * A template's verdict gives its hours per year, or says that there is no goal.
 * Four templates have a verdict that rests on assumed failure data
 * (ASSUMED-RANGE-1); each of them must show its own sentence, word for word.
 * Only the simulated hours may differ, and they must fit the sentence: "not
 * reached" needs more than the goal in the good case, "not decided" the goal
 * between the two cases. Returns null when the text passes, else the message
 * the step asserts with. */
const GOAL_H = 3
const MISSED = {
  text: 'Not reached, even in the good case of the assumed failure data. Shortfall: {good} h a year even in the good case, for a goal of 3 h a year.',
  fits: ({ good }) => good > GOAL_H,
}
const open = reason => ({
  text: `Not decided. ${reason} Shortfall: {good} h a year in the good case, {bad} in the bad case, for a goal of 3 h a year.`,
  fits: ({ good, bad }) => good <= GOAL_H && bad > GOAL_H,
})
const ON_ASSUMED_DATA = {
  eh_datacenter: MISSED,
  eh_datacenter_staged: MISSED,
  eh_site: open('The app could not tell which machine decides. Enter the failure rates and repair times you know.'),
  eh_concentrator_staged: open('It depends on “grid_import”: in the good case the goal is reached, in the bad case it is missed. Enter its failure rate and repair time. That can settle it.'),
}
const HOURS_OR_NO_GOAL = /\d+(\.\d+)? h\/yr|No reliability goal is set|No reliability verdict for this site type/

/** The hours in `verdict` when it is `text` word for word, else null. */
function hoursIn(text, verdict) {
  const pattern = text.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{(\w+)\}/g, '(?<$1>\\d+(?:\\.\\d+)?)')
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
