// What the investment case compares and what it needs to run, in plain words
// (template-e2e issue 22, slice S2). Guided's Investment tile and Expert's
// Investment case show the same words through InvestmentCaseRunPanel. Raw
// codes, asset ids and the server's 422 messages are never shown here.
import type { InvestmentCaseReportPayload, InvestmentCaseStudy } from '../../../api/types'
import { SolverInFlightError, StudyBusyError } from '../../../api/finance'
import { hasNoCounterfactual, isObj } from './financeModel'
import table from './investmentCaseNeeds.json'
import comparedWith from './comparedWith.json'

export type Need = 'solve' | 'connection' | 'cod' | 'finance'

/** The checklist's order: the order the inputs are set in. */
export const NEED_ORDER: readonly Need[] = ['solve', 'connection', 'cod', 'finance']

export const NEED_TEXT: Record<Need, { item: string; link: string }> = {
  solve: { item: 'A solved project', link: 'Run the solve' },
  connection: { item: "The site's connection, set for billing and priced by the comparison",
                link: 'Check the site connection' },
  cod: { item: 'A start date for each piece of new equipment', link: 'Set the start dates' },
  finance: { item: 'The finance inputs: tax rule and financing', link: 'Set the finance inputs' },
}

const NEED_OF: ReadonlyMap<string, Need> = new Map(
  NEED_ORDER.flatMap(need => (table[need] as string[]).map(code => [code, need] as const)))

/** The input a refusal code needs; null for a code with no plain fix (or none).
 *  A code's family is the part before its first ":" (`stream_unmapped:<stream>`). */
export function needOf(code: string | null | undefined): Need | null {
  if (!code) return null
  return NEED_OF.get(code.split(':')[0]) ?? null
}

/** Finance refusals whose sentence opens with the field and says what to enter (MONEY-YEAR-2,
 *  backend: services/finance/money_text.py); it stands in place of the need's general words. */
const NAMES_FIELD = new Set(['escalation_missing', 'money_year_real_basis', 'money_year_after_base_year', 'money_year_rate_too_high',
  'escalation_too_low'])

/** What the case compares, before a run. */
export const COMPARES = 'The investment case compares the site with this design against '
  + "the same site without the owner's new equipment, paying for its energy as it does today."
export const BEFORE_RUN = `Not run yet. ${COMPARES}`
/** The same, for a plant with no load: it pays no energy bill (template-e2e 64, UX). True on
 *  either basis, whether or not the comparison keeps existing equipment. */
const WITHOUT_NEW = "the same site without the owner's new equipment"
export const COMPARES_NO_LOAD = `The investment case compares the site with this design against ${WITHOUT_NEW}.`
export const BEFORE_RUN_NO_LOAD = `Not run yet. ${COMPARES_NO_LOAD}`

/** The line before a run: without "Not run yet" where the host already shows it (`stateShown`). */
export function beforeRunText(noLoad: boolean, stateShown: boolean): string {
  if (noLoad) return stateShown ? COMPARES_NO_LOAD : BEFORE_RUN_NO_LOAD
  return stateShown ? COMPARES : BEFORE_RUN
}
export const RUNNING = 'Running the investment case…'
export const NEEDS_LEAD = 'The investment case needs:'
export const COULD_NOT_FINISH = 'The investment case could not finish.'
export const OPEN_IN_EXPERT = 'Open it in Expert for the details.'

/** The "could not finish" line: the run's own reason when it states one (a
 *  money-year refusal names both years and the way out, issue 03); without one,
 *  Guided points to Expert. */
export function couldNotFinish(mode: 'guided' | 'expert', detail: string | null, internal = false): string {
  // An internal error's text is a raw exception, not a sentence: Guided never shows it.
  if (detail && !(internal && mode === 'guided')) return `The investment case could not finish: ${detail.replace(/\.$/, '')}.`
  return mode === 'guided' ? `${COULD_NOT_FINISH} ${OPEN_IN_EXPERT}` : COULD_NOT_FINISH
}

const COMPARED = "Compared with: the same site's energy bill and connection costs without the owner's new equipment."
const NOT_RE_PLANNED = 'Existing equipment runs as it did and is not re-planned.'
/** A plant with no load has no energy bill to compare with (TRIAGE-1201, template-e2e 64):
 *  the report's `no_load_basis` names what it is compared with. */
const NO_LOAD_LINE: ReadonlyMap<unknown, string> = new Map([
  ['no_plant', `Compared with: ${comparedWith.no_plant}.`],
  ['existing_only', `Compared with: ${comparedWith.existing_only}.`],
])
/** A no-load plant's report stored before `no_load_basis` on the site-today basis: whether
 *  the baseline kept equipment is not known, so the line says only what is true of both. */
const NO_LOAD_UNKNOWN = `Compared with: ${WITHOUT_NEW}.`
const NOT_COMPARED = "Not compared with anything. This is the design's own cash flow, not a saving against today."


/** What a finished run compared, in our own words, keyed on the report's
 *  counterfactual basis (backend: services/finance/case.py, the
 *  `counterfactual` supply cost — the same site's bill, commodity and
 *  connection lines without the owner's investable assets; report.py names
 *  the basis `analytic` or `site_today`). The engine's sentence is never shown.
 *  A plant with no load is compared with no plant, or with its existing
 *  equipment only (the report's `no_load_basis`); a report stored before that
 *  field reads the registry's `no_load` (`noLoad`) instead. */
export function comparedLine(report: InvestmentCaseReportPayload, noLoad = false): string {
  const payload = report.sections?.project?.payload
  const p = isObj(payload) ? payload : {}
  const cf = isObj(p.counterfactual) ? p.counterfactual : null
  if (hasNoCounterfactual(report)) return NOT_COMPARED
  const basis = typeof cf?.counterfactual_basis === 'string' ? cf.counterfactual_basis : null
  if (cf && 'no_load_basis' in cf) {
    const line = NO_LOAD_LINE.get(cf.no_load_basis)
    if (line) return line
  } else if (noLoad) {
    return basis === 'site_today' ? NO_LOAD_UNKNOWN : NO_LOAD_LINE.get('no_plant')!
  }
  return basis === 'analytic' ? `${COMPARED} ${NOT_RE_PLANNED}` : COMPARED
}

/** Why a run did not start or finish, in the words the panel shows. */
export type Blocker =
  /** `detail`: the refusal's own sentence, shown for a finance need when it names the field (`NAMES_FIELD`),
   *  or why a solved project needs a new solve, in place of the need's own words. */
  | { kind: 'needs'; needs: Need[]; detail?: string }
  | { kind: 'wait'; text: string }
  /** No plain fix; `detail` is a stored run's own reason (Expert shows it). */
  | { kind: 'unknown'; detail: string | null; internal?: boolean }

const errorCode = (e: unknown): string | null => {
  if (e instanceof StudyBusyError) return e.code ?? null
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return isObj(d) && typeof d.code === 'string' ? d.code : null
}

/** Every need a start refusal names (issue 40): its `detail.needs`, else its code's. */
function refusalNeeds(e: unknown): Need[] {
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  const listed = e instanceof StudyBusyError ? e.needs
    : isObj(d) && Array.isArray(d.needs) ? d.needs : undefined
  const codes = [errorCode(e), ...(listed ?? [])]
  return NEED_ORDER.filter(n => codes.some(c => typeof c === 'string' && needOf(c) === n))
}

/** A stored run's reason without its code: a refusal is stored as
 *  "<code>: <detail>" (services/finance/case.py, FinanceRefused). */
function reasonOf(study: InvestmentCaseStudy, code: string | null): string | null {
  const text = (study.message || study.error || '').trim()
  if (!code) return text || null
  if (text === code) return null
  return (text.startsWith(`${code}: `) ? text.slice(code.length + 2) : text) || null
}

/** The blocker a start refusal (`err`) or a refused / failed run (`study`)
 *  shows; null when neither blocks. A busy 409 (another study or a solve) is
 *  "wait" with the server's sentence; a code with no plain fix is "unknown". */
export function blockerOf(err: unknown, study: InvestmentCaseStudy | null | undefined): Blocker | null {
  if (err) {
    if (err instanceof SolverInFlightError) return { kind: 'wait', text: 'a solve is running; wait for it to finish.' }
    if (needOf(errorCode(err))) return { kind: 'needs', needs: refusalNeeds(err) }
    if (err instanceof StudyBusyError) return { kind: 'wait', text: err.message }
    return { kind: 'unknown', detail: null }
  }
  if (study && ['refused', 'error', 'failed'].includes(String(study.status))) {
    const code = study.error_code ?? study.code ?? null
    const need = needOf(code)
    const why = NAMES_FIELD.has(String(code).split(':')[0]) || (need === 'solve' && code !== 'not_solved') ? reasonOf(study, code) : null
    return need ? { kind: 'needs', needs: [need], ...(why ? { detail: why } : {}) } : { kind: 'unknown', detail: reasonOf(study, code), ...(code === 'internal_error' ? { internal: true } : {}) }
  }
  return null
}
