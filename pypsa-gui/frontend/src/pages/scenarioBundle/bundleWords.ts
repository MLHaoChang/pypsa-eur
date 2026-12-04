// The plain words of the "Three futures" manager (DC chain 31 PR B, UX (41)).
// No raw status or error code reaches the screen (UX-RULES-1122): each key
// has its words here, and backend/tests/test_scenario_bundle_words.py fails
// when bundle_run.py writes a status or error kind these maps do not name.
import type { BundleFork, BundleRun, ChainStage, Overrides } from '../../api/scenarioBundle'
import { money } from '../../utils/money'
import { signFirstEuro } from '../../utils/format'
import { DC_TEMPLATES } from '../hubDesign/dcLoadForm'

export const RUN_STATUS_WORDS = {
  queued: 'Waiting to start',
  running: 'Running',
  done: 'Done',
  done_with_failures: 'Finished, not all futures',
  failed: 'Failed',
  interrupted: 'Interrupted',
  aborted: 'Stopped',
} as const

export const STEP_STATUS_WORDS = {
  queued: 'waiting',
  running: 'running',
  done: 'done',
  failed: 'failed',
  stopped: 'stopped',
} as const

export const ERROR_KIND_WORDS = {
  fork_deleted: 'its copy was deleted',
} as const

/** Any status these maps do not name: plain words, never the key. */
export const UNKNOWN_STATUS = 'Status not recognised'
const UNKNOWN_STEP = 'status not recognised'
const UNKNOWN_ERROR = 'it did not finish'

export const RUNNING_REASON = 'The three futures are running…'
export const MAKING_REASON = 'The three futures are being made…'

export type Tone = 'ok' | 'warn' | 'bad' | 'neutral' | 'busy'

const has = <T extends object>(m: T, k: string | null | undefined): k is Extract<keyof T, string> =>
  k != null && Object.prototype.hasOwnProperty.call(m, k)

export function runWords(status: string): { text: string; tone: Tone; known: boolean } {
  if (!has(RUN_STATUS_WORDS, status)) return { text: UNKNOWN_STATUS, tone: 'neutral', known: false }
  const tone: Tone = status === 'done' ? 'ok'
    : status === 'done_with_failures' ? 'warn'
    : status === 'queued' || status === 'running' ? 'busy'
    : 'bad'
  return { text: RUN_STATUS_WORDS[status], tone, known: true }
}

export function stepWords(status: string | null | undefined): string {
  return has(STEP_STATUS_WORDS, status) ? STEP_STATUS_WORDS[status] : UNKNOWN_STEP
}

export function errorKindWords(kind: string | null | undefined): string {
  return has(ERROR_KIND_WORDS, kind) ? ERROR_KIND_WORDS[kind] : UNKNOWN_ERROR
}

/** "2 of 3 futures did not finish: High load, Dear fuel". */
export function failureBanner(run: BundleRun, forks: BundleFork[]): string | null {
  if (run.status !== 'done_with_failures') return null
  const failed = run.failed ?? []
  const names = failed.map(f => futureName(f.slot, forks))
  const n = failed.length
  return `${n} of ${forks.length} ${forks.length === 1 ? 'future' : 'futures'} did not finish: ${names.join(', ')}`
}

/** One failed future: name · status word · plain reason. */
export function failureRow(f: NonNullable<BundleRun['failed']>[number], forks: BundleFork[]): string {
  // A known kind in its words; otherwise the server's own reason, labelled.
  const reason = has(ERROR_KIND_WORDS, f.error_kind) ? ERROR_KIND_WORDS[f.error_kind]
    : f.reason ? labelled(f.reason) : UNKNOWN_ERROR
  return [futureName(f.slot, forks), stepWords(f.status), reason].join(' · ')
}

export function futureName(slot: number, forks: BundleFork[]): string {
  return forks.find(f => f.slot === slot)?.name ?? `Future ${slot}`
}

/** The labels a field opens with, unit or "×" included (UX (41) 3). */
export const OVERRIDE_LABELS: Record<keyof Overrides, string> = {
  stress_member: 'Stress member',
  load_growth: 'Load growth (×)',
  fuel_price: 'Fuel price (×)',
  availability_target: 'Availability target (%)',
}

/** A server sentence that names an override key reads with its label. */
export function labelled(message: string): string {
  let out = message
  for (const [k, label] of Object.entries(OVERRIDE_LABELS)) {
    out = out.split(`'${k}'`).join(label).split(k).join(label)
  }
  return out
}

const lowerFirst = (s: string) => (/^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s)

/** The study chain's stage labels (record.STAGE_LABELS) in a user's words;
 *  backend/tests/test_scenario_bundle_words.py checks every label is here. */
export const STAGE_WORDS = {
  'Inputs and assumptions': 'inputs and assumptions',
  'Load and load-side BESS': 'load and load-side battery',
  'Time base': 'time base',
  'Reliability (RAM)': 'reliability (RAM)',
  'Capacity planning': 'capacity planning',
  'Resilient dispatch': 'resilient dispatch',
  'Dynamics': 'dynamics',
  'Report': 'report',
} as const

export const stageWords = (label: string): string =>
  has(STAGE_WORDS, label) ? STAGE_WORDS[label] : lowerFirst(label)

/** "Judged on capacity planning: load and load-side battery, time base and
 *  reliability (RAM) not run yet." One sentence, a colon, no "; " chain. */
export function skippedSentence(skipped: string[]): string | null {
  if (skipped.length === 0) return null
  const names = skipped.map(stageWords)
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  return `Judged on capacity planning: ${list} not run yet.`
}

export const OUT_OF_DATE =
  'Out of date: the inputs changed after the last run. Run again to see the figures.'

/** A future whose planning stage reads out of date (rule (ag)). */
export function planningOutOfDate(stages: ChainStage[] | undefined): boolean {
  const p = (stages ?? []).find(s => s.stage === 'planning')
  return p?.status === 'out_of_date' || p?.freshness === 'stale'
}

/** "-€1.2 m" style, one notation (rule (ap)). */
export function costWords(cost: number): string {
  return signFirstEuro(cost, money(cost))
}

/** The server's reason, plain: it starts with its cause, capitalised. */
export function reasonWords(reason: string | null | undefined): string {
  // The view's "this future is <step status> in the current run" (UX (41) 5).
  const step = /^no lifecycle cost: this future is (\w+) in the current run$/.exec(reason ?? '')?.[1]
  if (step) {
    return step === 'queued' || step === 'running'
      ? 'This future has not finished yet in the current run.'
      : 'This future did not finish in the current run.'
  }
  const r = (reason ?? '').replace(/^no lifecycle cost: /, '')
  return r ? r[0].toUpperCase() + r.slice(1) : 'No lifecycle cost'
}

/** Availability target: the server holds a fraction, the field shows %. */
export const toPercent = (f: number) => Math.round(f * 1e6) / 1e4
export const fromPercent = (p: number) => Math.round(p * 1e4) / 1e6

/** The templates with a study chain, where "Three futures" is offered. */
export function hasStudyChain(templateId: string | null | undefined): boolean {
  return !!templateId && DC_TEMPLATES.includes(templateId)
}

/** The Guided drawer's field for "Three futures" (App.tsx renders the manager). */
export const SCENARIO_BUNDLE_FIELD = 'scenario_bundle'

/** What a blank override means (UX (41) 6). */
export const BLANK_HINT = 'Blank: as the base project'

/** The stress bundle's member ids in words; an unknown id reads as itself. */
export const MEMBER_WORDS: Record<string, string> = {
  best: 'Best case',
  average: 'Average case',
  worst: 'Worst case',
}
export const memberWords = (id: string): string => MEMBER_WORDS[id] ?? id

const UNREADABLE_SETTINGS = 'The stored settings of this future cannot be read.'

/** A stored overrides problem (bundle.read_overrides) opened with the field's
 *  label: "Load growth (×): 7 is outside 0.5 to 3. Change it and save." A
 *  problem that names no single field reads as one plain sentence (UX (41)). */
export function overridesProblemWords(problem: string): string {
  const body = problem.replace(/^the scenario overrides cannot be read: /, '')
  const parts = body.split('; ').map(part => {
    for (const [key, label] of Object.entries(OVERRIDE_LABELS)) {
      if (!part.startsWith(`${key} `)) continue
      const rest = part.slice(key.length + 1)
      const range = /^must be between (\S+) and (\S+), not (\S+)$/.exec(rest)
      const words = range ? `${range[3]} is outside ${range[1]} to ${range[2]}`
        : rest === 'must be a finite number' ? 'it must be a number'
        : rest.replace(/^'([^']*)' is not a member of the stress bundle.*$/,
          (_m, id: string) => `“${memberWords(id)}” is not one of the stress members`)
      return `${label}: ${words}.`
    }
    return null
  })
  if (parts.length === 0 || parts.some(p => p === null)) return UNREADABLE_SETTINGS
  return `${parts.join(' ')} Change ${parts.length > 1 ? 'them' : 'it'} and save.`
}
