/** E5-21: why the effect of solar and wind ageing is not known, in one sentence. The words are
 *  `services/finance/ageing_words.py`'s; a backend test holds `ageingReasons.json` to them. */
import words from './ageingReasons.json'

const REASONS = words.reasons as Record<string, string[]>
const TARGETS = words.targets as Record<string, string>
/** An ageing code, with any section it is prefixed by. */
const CODE = /(?:[A-Za-z_]+:)*ageing_not_established:(.*?)(?=; |, |$)/g

export const AGEING_KEY = 'ageing_not_established:'

/** The most yearly targets a sentence names. */
const MOST = 5

function namedTargets(targets: string): string {
  const names = targets.split(',').filter(Boolean).map(t => `“${TARGETS[t] ?? t}”`)
  if (!names.length) return ''
  const more = names.length > MOST ? ` and ${names.length - MOST} more` : ''
  return ` (${names.slice(0, MOST).join(', ')}${more})`
}

/** The sentence for `reason`, the part after `ageing_not_established:`. */
export function ageingWords(reason: string): string {
  let [code, condition, ...named] = reason.split(':')
  let targets = ''
  if (code.endsWith('_solve_stopped') && condition === 'time_limit') code += '_time_limit'
  if (code === 'aged_solve_failed' && condition?.startsWith('infeasible')) {
    code = 'aged_solve_failed_infeasible'
    targets = namedTargets(named.join(':').replace(/^targets=/, ''))
  }
  const [because, step] = REASONS[code] ?? REASONS.other
  const said = words.sentence.replace('{reason}', because.replace('{targets}', targets))
  return step ? `${said} ${step}` : said
}

/** A yearly target left out of a side's aged solve, from the flag's
 *  `<plan|today>:<target>[:<reached>:<asked>]`; the unserved-load limit in MWh a year. */
export function ageingMissedWords(v: string): string {
  const [side, ...rest] = v.split(':')
  const read = rest.length > 2
  const target = (read ? rest.slice(0, -2) : rest).join(':')
  const [reached, asked] = rest.slice(-2).map(Number)
  const name = `“${TARGETS[target] ?? target}”`
  const where = side === 'today' ? 'On the site as it stands today, with aged output' : 'With aged output'
  const without = 'The effect of ageing is worked out without the yearly targets.'
  if (!read) return `${where}, not every yearly target can be met, ${name} among those left out. ${without}`
  const said = (n: number) => n.toLocaleString('en-US', { maximumFractionDigits: 1 })
  const share = target === 'min_renewable_fraction' || target === 'min_cfe_share'
  const values = target === 'ens_cap_permyriad'
    ? `${said(reached)} MWh a year go unserved; the limit allows ${said(asked)} MWh`
    : share ? `${said(reached * 100)}% reached, ${said(asked * 100)}% asked`
      : `${said(reached)} reached, ${said(asked)} asked`
  return `${where}, ${name} is missed: ${values}. ${without}`
}

/** `note` with every ageing code in it said as its sentence, each once and first. */
export function ageingNote(note: string): string {
  if (!note.includes(AGEING_KEY)) return note
  const said = note.replace(CODE, (_m, reason: string) => ageingWords(reason))
  const parts = [...new Set(said.split('; '))]
  return [...parts.filter(p => p.startsWith('Not established:')),
          ...parts.filter(p => !p.startsWith('Not established:'))].join('; ')
}
