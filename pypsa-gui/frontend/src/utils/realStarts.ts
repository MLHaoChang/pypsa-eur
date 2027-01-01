// Words for sites whose process units are planned with real starts and stops (E1-30): the time that takes, and
// options whose costs are too close for their plans to decide. And the time the reliability check takes.
import type { EhReadiness } from '../api/simulation'

const MOST_NAMES = 5

/** Said before a study starts; null where neither its plans nor its reliability check take long. */
export function studyTimeNote(r: Pick<EhReadiness, 'real_starts' | 'many_years' | 'estimated_solves'> | null | undefined): string | null {
  return [realStartsNote(r), r?.many_years ? MANY_YEARS_NOTE : null].filter(Boolean).join(' ') || null
}

const MANY_YEARS_NOTE = 'The reliability check takes the good and the bad case of the assumed failure data, simulates up to 256,000 years '
  + 'for each, and stops when the goal is decided. With generators that can fail to start, it can take several minutes, and about '
  + 'an hour for a plan in stages.'

function realStartsNote(r: Pick<EhReadiness, 'real_starts' | 'estimated_solves'> | null | undefined): string | null {
  if (!r?.real_starts) return null
  const plans = r.estimated_solves === 1 ? 'about 1 plan' : `about ${r.estimated_solves} plans`
  return `This site has process units, planned with real starts and stops. One plan can take many minutes, and this study makes ${plans}: `
    + 'it can take several hours, and stops searching after 24 hours. For a quicker, less exact study, set a time limit or switch real starts '
    + 'off in Solver settings > Dispatch (Expert).'
}

/** `subject` is what was chosen, `names` what it is not decided against. */
export function notDecidedNote(subject: string, names: string[]): string {
  const shown = names.slice(0, MOST_NAMES).map(n => `“${n}”`)
  const more = names.length - shown.length
  if (more > 0) shown.push(`${more} more`)
  const list = shown.length < 2 ? shown.join('') : `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}`
  return `${subject} is not decided against ${list}: the costs differ by less than the precision of the plans.`
}
