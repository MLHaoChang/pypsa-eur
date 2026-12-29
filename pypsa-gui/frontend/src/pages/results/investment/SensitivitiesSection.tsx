// The investment case's sensitivities (business-case 20, owner decision
// TRIAGE-1201; UX 38 plan GO): how NPV and IRR move when one driver changes.
// Each of the ten steps re-solves the saved project through the run queue,
// one after another; finished bars are drawn as they land. The step sizes
// are stated on every row, and what the chart does not model is said under it
// in words, not only in a tooltip.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  icSensitivitiesApi, refusalMessage,
  type SensitivitiesPayload, type SensitivityDriver, type SensitivityStep,
} from '../../../api/icSensitivities'
import { nk } from '../../../utils/queryKeys'
import { useUIStore } from '../../../store/uiStore'
import { SYMBOL } from '../../../utils/money'
import TornadoChart, {
  deltaMoney, signedMoney, tickText, type TornadoBar, type TornadoFormat,
} from '../TornadoChart'

const MINUS = '−'
const STEPS_TOTAL = 10

/** What the chart does not model (the chip's tooltip repeats it). */
export const NOT_MODELLED =
  'Not modelled: price paths, weather years and probabilities.'

/** The chart's note, said once (UX 39 #3): the intro already says how a step runs. */
const STEP_NOTE = 'Each step changes one driver. The others stay at the base.'

/** The Guided and Expert words (UX 34: no "solve" or "dispatch" in Guided). */
export const WORDS = {
  guided: {
    intro: 'How NPV and IRR move when one driver changes. Each step runs the optimisation again '
      + `with one driver changed: ${STEPS_TOTAL} runs, one after another, minutes each.`,
    note: STEP_NOTE,
  },
  expert: {
    intro: 'How NPV and IRR move when one driver changes. Each step re-solves the dispatch '
      + `with one driver changed: ${STEPS_TOTAL} runs through the run queue, minutes each.`,
    note: STEP_NOTE,
  },
} as const

/** Why "Run sensitivities" is disabled, one sentence per state (UX 38 #6). */
export type Blocked = 'not_run' | 'out_of_date' | 'refused' | 'running' | null
export const BLOCKED_TEXT: Record<Exclude<Blocked, null>, string> = {
  not_run: 'Run the investment case first: the steps start from its NPV.',
  out_of_date: 'Out of date: the inputs changed after the last run. Run again to see the figures.',
  refused: 'The investment case was refused, so it has no NPV to step from.',
  running: 'Wait for the investment case to finish.',
}

/** "±10 %", "±1 pp", "±0.25 pp/yr". */
export function stepText(d: SensitivityDriver, sign: '±' | '+' | typeof MINUS = '±'): string {
  const n = d.step * 100
  return `${sign}${Number(n.toPrecision(3))}${' '}${d.unit}`
}

/** A step's input as the chart's ends write it: "−10 %", "+1 pp". */
function inputText(value: number, unit: string | null): string {
  return `${value < 0 ? MINUS : '+'}${Number(Math.abs(value).toPrecision(3))}${' '}${unit ?? ''}`
}

/** The step's state in the run queue's words; a stop or a failure says why. Guided ends a
 *  failure's reason before the solver's own term in brackets, e.g. "(infeasible)" (UX 39 #1). */
export function stepStateText(s: SensitivityStep | undefined, mode: 'guided' | 'expert' = 'expert'): string {
  switch (s?.status) {
    case 'queued': return 'Waiting in queue'
    case 'running': return 'Running'
    case 'done': return 'Finished'
    case 'failed': {
      const why = s.reason ?? 'the step stopped'
      return `Failed: ${mode === 'guided' ? why.replace(/\s*\([^()]*\)$/, '') : why}`
    }
    case 'stale': return 'Out of date'
    case 'stopped': return 'Stopped before it ran'
    default: return 'Not run yet'
  }
}

export type Measure = 'npv' | 'irr'

/** The tornado rows: a driver whose two steps both finished, largest swing first. */
export function tornadoRows(rec: SensitivitiesPayload, measure: Measure): TornadoBar[] {
  const rows: TornadoBar[] = []
  for (const d of rec.drivers) {
    const lo = rec.steps[`${d.key}:low`], hi = rec.steps[`${d.key}:high`]
    if (lo?.status !== 'done' || hi?.status !== 'done') continue
    const a = lo[measure] ?? null, b = hi[measure] ?? null
    rows.push({
      key: d.key, label: `${d.label} ${stepText(d)}`, unit: d.unit,
      low_value: -d.step * 100, high_value: d.step * 100,
      npv_low: a, npv_high: b, swing: a != null && b != null ? Math.abs(b - a) : null,
    })
  }
  return rows.sort((x, y) => (y.swing ?? -1) - (x.swing ?? -1))
}

/** The base case and the steps whose IRR hangs on its early income (IRR-NOTE-1): the first note in full, of
 *  the others the figures alone. */
export function irrStepNotes(rec: SensitivitiesPayload): string[] {
  const marked = [
    { name: 'Base case', ...rec.base },
    ...rec.drivers.flatMap(d => (['low', 'high'] as const).map(side => (
      { name: `${d.label} ${stepText(d, side === 'low' ? MINUS : '+')}`, ...rec.steps[`${d.key}:${side}`] }))),
  ].filter(c => c.irr_note)
  if (!marked.length) return []
  const [first, ...rest] = marked
  return [`${first.name}: ${first.irr_note}`,
    ...(rest.length ? [`The same holds for: ${rest.map(c => `${c.name}: ${'irr_note_figures' in c ? c.irr_note_figures : ''}`).join('; ')}.`] : [])]
}

/** Each step is a plan of its own, solved to a small gap: how far the gaps of the base case and a step reach
 *  together, and which steps move the NPV by less. Null on a site without process units. */
export function precisionNote(rec: SensitivitiesPayload, currency: string): string | null {
  const base = rec.base
  if (base.precision == null || base.npv == null) return null
  const open: string[] = []
  const unknown: string[] = []
  let widest = base.precision
  for (const d of rec.drivers) {
    for (const side of ['low', 'high'] as const) {
      const s = rec.steps[`${d.key}:${side}`]
      if (s?.status !== 'done' || s.npv == null) continue
      const name = `${d.label} ${stepText(d, side === 'low' ? MINUS : '+')}`
      if (s.precision == null) { unknown.push(name); continue }
      const reach = base.precision + s.precision
      widest = Math.max(widest, reach)
      if (Math.abs(s.npv - base.npv) <= reach) open.push(name)
    }
  }
  const rough = signedMoney(Number(widest.toPrecision(2)), currency)
  const said = `The base case and each step are solved to a small remaining gap. Together the gaps can move an NPV difference by about ${rough}.`
  return [said,
    open.length && `These steps move the NPV by less, so they decide nothing: ${open.join(', ')}.`,
    unknown.length && `How far these steps can be trusted is not known: ${unknown.join(', ')}.`].filter(Boolean).join(' ')
}

export const finishedSteps = (rec: SensitivitiesPayload) =>
  Object.values(rec.steps).filter(s => s.status === 'done').length

/** An IRR in %, a change in pp. */
const pct = (v: number) => `${v < 0 ? MINUS : ''}${Math.abs(v * 100).toFixed(2)}${' '}%`
export const IRR_FORMAT: TornadoFormat = {
  value: pct,
  delta: (v, b) => `${v - b < 0 ? MINUS : '+'}${Math.abs((v - b) * 100).toFixed(2)}${' '}pp`,
  swing: v => `${Math.abs(v * 100).toFixed(2)}${' '}pp`,
  tick: (t, step) => {
    const digits = Math.min(3, Math.max(0, Math.ceil(-Math.log10(step * 100) - 1e-9)))
    return t === 0 ? '0' : `${t < 0 ? MINUS : ''}${Math.abs(t * 100).toFixed(digits)}`
  },
  axis: 'IRR (%)',
  unit: 'pct',
}

export function npvFormat(currency: string): TornadoFormat {
  return {
    value: v => signedMoney(v, currency),
    delta: (v, b) => deltaMoney(v, b, currency),
    swing: v => signedMoney(Math.abs(v), currency),
    tick: tickText,
    axis: `NPV (${SYMBOL[currency] ?? currency})`,
    unit: currency,
  }
}

export default function SensitivitiesSection({ blocked }: { blocked: Blocked }) {
  const project = useUIStore(s => s.currentProject)
  const mode = useUIStore(s => s.uiMode) === 'guided' ? 'guided' : 'expert'
  const words = WORDS[mode]
  const qc = useQueryClient()
  const key = nk(project, 'results', 'investment_case', 'sensitivities')
  const q = useQuery({
    queryKey: key, queryFn: icSensitivitiesApi.get,
    refetchInterval: query => (query.state.data?.status === 'running' ? 2000 : false),
  })
  const [measure, setMeasure] = useState<Measure>('npv')
  const [refusal, setRefusal] = useState<string | null>(null)
  const start = useMutation({
    mutationFn: icSensitivitiesApi.start,
    onMutate: () => setRefusal(null),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
    onError: e => setRefusal(refusalMessage(e)),
  })
  const stop = useMutation({
    mutationFn: icSensitivitiesApi.abort,
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
    onError: e => setRefusal(refusalMessage(e)),
  })
  const rec = q.data ?? null
  const running = rec?.status === 'running'
  const outOfDate = !!rec && !running && (rec.out_of_date || rec.status === 'stale')
  const currency = rec?.base.currency ?? 'EUR'
  const done = rec ? finishedSteps(rec) : 0
  const rows = rec && !outOfDate ? tornadoRows(rec, measure) : []
  const base = rec ? (measure === 'npv' ? rec.base.npv : rec.base.irr) : null
  const precision = rec ? precisionNote(rec, currency) : null
  const canStart = !blocked && !running && !start.isPending

  return (
    <section className="space-y-2" data-testid="ic-sensitivities" aria-labelledby="ic-sens-title">
      <h3 id="ic-sens-title" className="text-[11px] font-semibold">Sensitivities</h3>
      <p data-testid="ic-sens-intro">{words.intro}</p>
      <div className="flex flex-wrap items-center gap-2">
        {running ? (
          <button type="button" data-testid="ic-sens-stop" disabled={stop.isPending}
                  className="px-2 py-1 rounded border border-border hover:border-danger hover:text-danger"
                  onClick={() => stop.mutate()}>Stop</button>
        ) : (
          <button type="button" data-testid="ic-sens-run" disabled={!canStart}
                  className="px-2 py-1 rounded bg-accent text-white disabled:opacity-50"
                  onClick={() => start.mutate()}>{rec ? 'Run sensitivities again' : 'Run sensitivities'}</button>
        )}
        {blocked && !running && <span className="text-muted" data-testid="ic-sens-blocked">{BLOCKED_TEXT[blocked]}</span>}
        {refusal && <span className="text-warn" data-testid="ic-sens-refusal">Not started: {refusal}.</span>}
      </div>
      {outOfDate && (
        <p className="text-warn" data-testid="ic-sens-out-of-date">
          {BLOCKED_TEXT.out_of_date}</p>
      )}
      {rec && !outOfDate && (
        <>
          <div role="status" aria-busy={running} aria-live="polite" data-testid="ic-sens-steps">
            <ul className="grid grid-cols-[auto_auto_1fr] gap-x-3 gap-y-0.5">
              {rec.drivers.flatMap(d => (['low', 'high'] as const).map(side => {
                const s = rec.steps[`${d.key}:${side}`]
                return (
                  <li key={`${d.key}:${side}`} className="contents" data-testid={`ic-sens-step-${d.key}-${side}`}
                      data-status={s?.status ?? 'absent'}>
                    <span>{d.label}</span>
                    <span className="font-mono">{stepText(d, side === 'low' ? MINUS : '+')}</span>
                    <span className={s?.status === 'failed' || s?.status === 'stopped' ? 'text-warn' : 'text-muted'}>
                      {stepStateText(s, mode)}</span>
                  </li>
                )
              }))}
            </ul>
          </div>
          <div className="flex items-center gap-1" role="group" aria-label="Measure">
            {(['npv', 'irr'] as const).map(m => (
              <button key={m} type="button" aria-pressed={measure === m} data-testid={`ic-sens-measure-${m}`}
                      className={`px-2 py-0.5 rounded border ${measure === m ? 'border-accent font-semibold' : 'border-border'}`}
                      onClick={() => setMeasure(m)}>{m === 'npv' ? 'NPV' : 'IRR'}</button>
            ))}
          </div>
          <TornadoChart
            title={measure === 'npv' ? 'NPV by driver' : 'IRR by driver'}
            measure={measure === 'npv' ? 'NPV' : 'IRR'}
            rows={rows} base={base} currency={currency} baseWord="Base case"
            formatInput={inputText}
            format={measure === 'npv' ? npvFormat(currency) : IRR_FORMAT}
            note={words.note}
            filename={`investment-case-${measure}-sensitivities`}
            testId="ic-sens-tornado">
            <p className="text-[11px] text-muted mt-1" data-testid="ic-sens-caption">
              Each end of a bar names its step (low, high).{' '}
              {done < STEPS_TOTAL ? `${done} of ${STEPS_TOTAL} steps finished.` : `All ${STEPS_TOTAL} steps finished.`}
            </p>
            {measure === 'irr' && irrStepNotes(rec).map(n => (
              <p key={n} className="text-[11px] text-muted" data-testid="ic-sens-irr-note">{n}</p>
            ))}
            {precision && <p className="text-[11px] text-muted" data-testid="ic-sens-precision">{precision}</p>}
            <p className="text-[11px] text-muted" data-testid="ic-sens-not-modelled">{NOT_MODELLED}</p>
          </TornadoChart>
        </>
      )}
      {!rec && !q.isLoading && (
        <p className="text-[11px] text-muted" data-testid="ic-sens-not-modelled">{NOT_MODELLED}</p>
      )}
    </section>
  )
}
