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

/** `note` with every ageing code in it said as its sentence, each once and first. */
export function ageingNote(note: string): string {
  if (!note.includes(AGEING_KEY)) return note
  const said = note.replace(CODE, (_m, reason: string) => ageingWords(reason))
  const parts = [...new Set(said.split('; '))]
  return [...parts.filter(p => p.startsWith('Not established:')),
          ...parts.filter(p => !p.startsWith('Not established:'))].join('; ')
}
