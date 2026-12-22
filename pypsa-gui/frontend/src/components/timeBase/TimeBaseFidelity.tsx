// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// DC study chain step 3 (issue 12), "How the year is represented". Guided: the headline, the fidelity
// score with its band key, and the three stress cases in plain words. Expert: the same, plus the error
// per metric, the duration curves (288 h against the full year) and the members' traces. Every figure
// is read from `GET /projects/{name}/time-base-fidelity`. The view hides itself for a project that does
// not use linked days. Charts follow the RP-12 compare view (recharts, token colours, text alternative).
import { useQuery } from '@tanstack/react-query'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  FidelityRefusal, NOT_LINKED_KIND, timeBaseFidelityApi,
  type DurationCurve, type MemberTrace, type TimeBaseFidelity as Payload,
} from '../../api/timeBaseFidelity'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import ResultState from '../ResultState'
import { SkeletonLines } from '../Skeleton'
import {
  bandKey, fmtFigure, fmtPct, headline, METRIC_UNITS, scoreLine, stressSentence, worstLine,
} from './timeBaseWords'
import { failedReadState } from '../ResultState'

export const TIME_BASE_ROOT = 'timeBaseFidelity'

export function useTimeBaseFidelity() {
  const project = useUIStore(s => s.currentProject)
  return useQuery<Payload, FidelityRefusal>({
    queryKey: nk(project, TIME_BASE_ROOT),
    queryFn: () => timeBaseFidelityApi.get(project as string),
    enabled: !!project,
    retry: false,
  })
}

const UNAVAILABLE = 'The time base could not be read. Try again in a moment.'

function Summary({ d }: { d: Payload }) {
  const score = scoreLine(d)
  const worst = worstLine(d)
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-[9px] font-semibold uppercase tracking-wide text-muted">How the year is represented</p>
      <p data-testid="time-base-headline" className="text-[15px] font-semibold leading-tight text-text">{headline(d)}</p>
      {score ? (
        <p data-testid="time-base-score" className="text-[13px] font-semibold text-text">{score}</p>
      ) : (
        <p data-testid="time-base-no-score" className="text-[12px] text-muted">No score: {d.score.reason}</p>
      )}
      <p data-testid="time-base-band-key" className="text-[11px] text-muted">{bandKey(d)}</p>
      {worst && <p className="text-[12px] text-text">{worst}</p>}
      <ul data-testid="time-base-stress" className="flex flex-col gap-1">
        {d.stress_cases.map(c => (
          <li key={c.id} className="text-[12px] text-text">{stressSentence(c)}</li>
        ))}
      </ul>
      {d.notes.map(n => <p key={n} className="text-[11px] text-muted">{n}</p>)}
    </div>
  )
}

function ErrorTable({ d }: { d: Payload }) {
  return (
    <table data-testid="time-base-errors" className="w-full text-left text-[11px]">
      <caption className="sr-only">Linked days against the full year, computed by the server</caption>
      <thead>
        <tr className="text-muted">
          <th scope="col" className="py-1 font-normal">Metric</th>
          <th scope="col" className="py-1 text-right font-normal">Full year</th>
          <th scope="col" className="py-1 text-right font-normal">Linked days</th>
          <th scope="col" className="py-1 text-right font-normal">Error</th>
        </tr>
      </thead>
      <tbody>
        {d.metrics.map(m => {
          const unit = METRIC_UNITS[m.id]
          return (
            <tr key={m.id} className="border-t border-border/40 align-top">
              <th scope="row" className="py-1 font-normal">{m.label}</th>
              <td className="py-1 text-right font-mono">{fmtFigure(m.full, unit)}</td>
              <td className="py-1 text-right font-mono">{fmtFigure(m.linked, unit)}</td>
              <td className="py-1 text-right font-mono">
                {m.error_pct === null ? '—' : fmtPct(m.error_pct)}
              </td>
              {m.error_pct === null && m.reason && (
                <td className="py-1 pl-2 text-left text-muted">{m.reason}</td>
              )}
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

const FULL_KEY = 'Full year (8,760 h)'
const LINKED_KEY = 'Linked days (288 h)'

/** The key names the hours from the payload (a leap year or a finer step changes them). */
export function curveKeys(d: Payload): { full: string; linked: string } {
  const fmt = (h: number) => h.toLocaleString('en-GB', { maximumFractionDigits: 0 })
  const full = Math.round(d.duration_curves.full.total_hours)
  const linked = d.steps_linked
  return {
    full: full === 8760 ? FULL_KEY : `Full year (${fmt(full)} h)`,
    linked: linked === 288 ? LINKED_KEY : `Linked days (${fmt(linked)} steps)`,
  }
}

const rows = (c: DurationCurve) => c.hours.map((h, i) => ({ x: h, y: c.net_load_mw[i] }))

function KeyItem({ colour, dash, label }: { colour: string; dash?: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-text">
      <svg width="22" height="6" aria-hidden="true">
        <line x1="0" y1="3" x2="22" y2="3" stroke={colour} strokeWidth="2" strokeDasharray={dash} />
      </svg>
      {label}
    </span>
  )
}

const COLOURS = ['var(--color-info)', 'var(--color-text)', 'var(--color-warn)']
const DASHES: Array<string | undefined> = [undefined, '5 3', '2 3']

function DurationChart({ d }: { d: Payload }) {
  const keys = curveKeys(d)
  const { full, linked } = d.duration_curves
  return (
    <figure data-testid="time-base-duration" className="flex flex-col gap-1">
      <figcaption className="text-[11px] text-muted">Duration curve · net load, highest first</figcaption>
      <div className="flex flex-wrap gap-3">
        <KeyItem colour="var(--color-info)" label={keys.full} />
        <KeyItem colour="var(--color-text)" dash="5 3" label={keys.linked} />
      </div>
      <div className="h-40" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart margin={{ top: 5, right: 12, left: 0, bottom: 16 }}>
            <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" />
            <XAxis type="number" dataKey="x" domain={[0, 'dataMax']} tick={{ fontSize: 9 }}
              label={{ value: 'Hours of the year', position: 'insideBottom', offset: -8, fontSize: 9 }} />
            <YAxis width={44} tick={{ fontSize: 9 }}
              label={{ value: 'Net load (MW)', angle: -90, position: 'insideLeft', fontSize: 9 }} />
            <Tooltip />
            <Line name={keys.full} data={rows(full)} dataKey="y" stroke="var(--color-info)" dot={false} isAnimationActive={false} />
            <Line name={keys.linked} data={rows(linked)} dataKey="y" stroke="var(--color-text)" strokeDasharray="5 3" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="sr-only" data-testid="time-base-duration-text">
        Net load duration curves. {keys.full} and {keys.linked} end at the same total hours.
      </p>
    </figure>
  )
}

function mergeTraces(traces: MemberTrace[]) {
  const n = Math.max(0, ...traces.map(t => t.net_load_mw.length))
  return Array.from({ length: n }, (_, i) => {
    const row: Record<string, number> = { x: i + 1 }
    traces.forEach(t => { if (i < t.net_load_mw.length) row[t.id] = t.net_load_mw[i] })
    return row
  })
}

function TraceChart({ d }: { d: Payload }) {
  const data = mergeTraces(d.member_traces)
  return (
    <figure data-testid="time-base-traces" className="flex flex-col gap-1">
      <figcaption className="text-[11px] text-muted">Stress cases · net load over the days each case stands in for, in calendar order</figcaption>
      <div className="flex flex-wrap gap-3" data-testid="time-base-traces-key">
        {d.member_traces.map((t, i) => (
          <KeyItem key={t.id} colour={COLOURS[i % COLOURS.length]} dash={DASHES[i % DASHES.length]} label={t.name} />
        ))}
      </div>
      <div className="h-40" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 5, right: 12, left: 0, bottom: 16 }}>
            <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" />
            <XAxis dataKey="x" type="number" domain={[1, 'dataMax']} tick={{ fontSize: 9 }}
              label={{ value: 'Hours in the days of each case', position: 'insideBottom', offset: -8, fontSize: 9 }} />
            <YAxis width={44} tick={{ fontSize: 9 }}
              label={{ value: 'Net load (MW)', angle: -90, position: 'insideLeft', fontSize: 9 }} />
            <Tooltip />
            {d.member_traces.map((t, i) => (
              <Line key={t.id} name={t.name} dataKey={t.id} stroke={COLOURS[i % COLOURS.length]}
                strokeDasharray={DASHES[i % DASHES.length]} dot={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

/** The view for the section-6 card (`mode="guided"`) and the Time Series panel (`mode="expert"`). */
export default function TimeBaseFidelity({ mode }: { mode: 'guided' | 'expert' }) {
  const q = useTimeBaseFidelity()
  if (!q.isPending && q.error?.status === 409 && q.error.kind === NOT_LINKED_KIND) return null
  if (q.isPending) return <SkeletonLines what="the time base" rows={4} testId="time-base-loading" />
  if (q.error) {
    // A 409 sentence is the server's plain words; anything else reads as unavailable.
    const reason = q.error.status === 409 && q.error.message ? q.error.message : UNAVAILABLE
    return (
      <ResultState state={failedReadState(q.error)} reason={reason}
        action={{ label: 'Try again', onClick: () => { void q.refetch() } }} />
    )
  }
  const d = q.data
  return (
    <section data-testid={`time-base-fidelity-${mode}`} className="flex flex-col gap-3" aria-label="How the year is represented">
      <Summary d={d} />
      {mode === 'expert' && (
        <>
          <ErrorTable d={d} />
          <DurationChart d={d} />
          <TraceChart d={d} />
        </>
      )}
    </section>
  )
}
