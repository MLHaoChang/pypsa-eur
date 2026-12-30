/** E5-21: why the effect of solar and wind ageing is not known, in one sentence. The words are
 *  `services/finance/ageing_words.py`'s; a backend test holds `ageingReasons.json` to them. */
import words from './ageingReasons.json'

const REASONS = words.reasons as Record<string, string[]>
const TARGETS = words.targets as Record<string, string>
/** An ageing code, with any section it is prefixed by. */
// A match starts only at the front of a run of prefixes, so a long text is read once.
const CODE = /(?<![A-Za-z_])(?<![A-Za-z_]:)(?:[A-Za-z_]+:)*ageing_not_established:(.*?)(?=; |, |$)/g
/** The list's own entry for `key`: a name from outside never finds a built-in one such as "constructor". */
const own = <T,>(list: Record<string, T>, key: string): T | undefined =>
  Object.prototype.hasOwnProperty.call(list, key) ? list[key] : undefined

export const AGEING_KEY = 'ageing_not_established:'

/** The most yearly targets a sentence names. */
const MOST = 5

function namedTargets(targets: string): string {
  const names = targets.split(',').filter(Boolean).map(t => `“${own(TARGETS, t) ?? t}”`)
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
  const [because, step] = own(REASONS, code) ?? REASONS.other
  const said = words.sentence.replace('{reason}', because.replace('{targets}', targets))
  return step ? `${said} ${step}` : said
}

/** What a row says where its ageing sentence already stands above it. */
export const AGEING_ABOVE = 'Not established: ageing of solar and wind, see above'
const LEAD = words.sentence.split('{reason}')[0]

/** `note` pointing back to `above` instead of saying it again. */
export const seeAbove = (note: string, above: string | null) =>
  above ? note.split(above).join(AGEING_ABOVE) : note

/** The texts of one card: an ageing sentence in full the first time, then pointed back to. */
export function ageingOnce<T extends string | null | undefined>(texts: T[]): (T | string)[] {
  const said = new Set<string>()
  return texts.map(t => !t?.includes(LEAD) ? t : said.has(t) ? AGEING_ABOVE : (said.add(t), t))
}

/** A yearly target left out of a side's aged solve, from the flag's
 *  `<plan|today>:<target>[:<reached>:<asked>]`; the unserved-load limit in MWh a year. */
export function ageingMissedWords(v: string): string {
  const [side, ...rest] = v.split(':')
  const read = rest.length > 2
  const target = (read ? rest.slice(0, -2) : rest).join(':')
  const [reached, asked] = rest.slice(-2).map(Number)
  const name = `“${own(TARGETS, target) ?? target}”`
  const where = side === 'today' ? 'On the site as it stands today, with aged output' : 'With aged output'
  const without = 'The effect of ageing is worked out without the yearly targets.'
  if (!read) return `${where}, not every yearly target can be met, ${name} among those left out. ${without}`
  const share = target === 'min_renewable_fraction' || target === 'min_cfe_share'
  // Enough digits to tell the value reached from the value asked.
  const shown = (n: number, digits: number) =>
    (share ? n * 100 : n).toLocaleString('en-US', { maximumFractionDigits: digits })
  let digits = 1
  while (digits < 6 && reached !== asked && shown(reached, digits) === shown(asked, digits)) digits++
  const [r, a] = [shown(reached, digits), shown(asked, digits)]
  const values = target === 'ens_cap_permyriad' ? `${r} MWh a year go unserved; the limit allows ${a} MWh`
    : share ? `${r}% reached, ${a}% asked`
      : target === 'co2_limit_t_per_yr' ? `${r} t CO₂ a year reached, the limit is ${a} t`
        : target === 'import_energy_cap_mwh_per_year' ? `${r} MWh a year imported, the cap is ${a} MWh`
          // A CO2 cap stored in the network; the time it covers is part of its name.
          : `${r} t CO₂ reached, the limit is ${a} t CO₂`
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
