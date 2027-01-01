// The campus run's harmonic impedance scan from the PCC (DC-SURFACE-1, DC grid readiness 12 part 3): the
// |Z|(h) envelope over the short-circuit cases and capacitor states, the characteristic orders marked, and each
// resonance (parallel |Z| peak or series |Z| minimum) against the grid code's clearance. Screening only: the run computes it after sizing; a
// run from before the scan stage, or a scan that could not run, says so instead of drawing an empty chart.
import {
  CartesianGrid, Line, LineChart, ReferenceArea, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { NOT_CALCULATED } from '../api/campusElectrical'
import type { HarmonicFilterResults, HarmonicResonance, HarmonicScan } from '../api/campusElectrical'
import { PageSection, Tag } from '../components/PageKit'
import { VerdictChip } from '../components/gridReadiness/GridReadinessScorecard'
import { CHART_AXIS, CHART_GRID, CHART_TOOLTIP, yAxisLabel } from './results/shared'
import { TableScroll } from './CampusInvestmentSection'
import CampusHarmonicFilterBlock, { chosenRow } from './CampusHarmonicFilterBlock'

const CASE_LABEL: Record<string, string> = {
  max: 'Maximum short circuit', min: 'Minimum short circuit', normal: 'Normal short circuit',
}

function fig(v: number | null | undefined, digits = 3): string {
  return v == null || !isFinite(v) ? '—' : `${Number(v.toPrecision(digits))}`
}

/** A figure and its unit, kept together; a missing figure is "—" alone, with no unit after it. */
function figUnit(v: number | null | undefined, unit: string, digits = 3): string {
  const f = fig(v, digits)
  return f === '—' ? f : `${f}\u00A0${unit}`
}

/** 6k±1 up to `hMax`: 5, 7, 11, 13 … */
export function characteristicOrders(hMax: number): number[] {
  const out: number[] = []
  for (let k = 1; 6 * k - 1 <= hMax; k++) {
    out.push(6 * k - 1)
    if (6 * k + 1 <= hMax) out.push(6 * k + 1)
  }
  return out
}

/** gridspine's capacitor state "C1=2/3;C2=0/1" in words: "Capacitor banks C1: 2 of 3 steps, C2: 0 of 1 step".
 *  null without a switched bank ("none"). */
export function capStateText(state: string | null | undefined): string | null {
  if (!state || state === 'none') return null
  const banks = state.split(';').map(part => {
    const m = /^(.*)=(\d+)\/(\d+)$/.exec(part)
    return m ? `${m[1]}: ${m[2]} of ${m[3]} ${m[3] === '1' ? 'step' : 'steps'}` : part
  })
  return `${banks.length === 1 ? 'Capacitor bank' : 'Capacitor banks'} ${banks.join(', ')}`
}

/** A run from before GC-01e has no `kind`: every row was a parallel resonance. */
const isSeries = (r: HarmonicResonance): boolean => r.kind === 'series'

const dotColour = (r: HarmonicResonance): string => r.verdict === 'flag' ? 'var(--color-warn)' : 'var(--color-muted)'

/** Only "clear" passes: any verdict this build does not know is not a pass. */
const chipOf = (v: HarmonicResonance['verdict']) => v === 'flag' ? 'warn' : v === 'clear' ? 'pass' : 'unknown'

/** A row with figures; the row that stands for switch positions not scanned has none. */
const hasFigures = (r: HarmonicResonance) => r.h_r != null

function ResonanceRow({ r }: { r: HarmonicResonance }) {
  const caps = capStateText(r.cap_state)
  if (!hasFigures(r)) {
    return (
      <tr data-testid="scan-unscanned" className="border-t border-border">
        <td colSpan={4} className="py-1 pr-3 align-top">{r.note ?? 'Switch positions that were not scanned.'}</td>
        <td className="align-top"><VerdictChip verdict="unknown" word="Not judged" /></td>
      </tr>
    )
  }
  return (
    <tr data-testid="scan-resonance" className="border-t border-border">
      <td className="py-1 pr-3 align-top whitespace-nowrap">
        {CASE_LABEL[r.case] ?? r.case}
        {r.position && (
          <span data-testid="scan-position" className="block text-muted whitespace-normal max-w-[28ch]">
            {r.position === 'normal' ? 'Normal switch position' : `Switch position ${r.position}`}
          </span>
        )}
        {caps && <span className="block text-muted">{caps}</span>}
      </td>
      <td className="pr-3 align-top whitespace-nowrap tabular-nums">
        <span data-testid="scan-kind" className="block text-muted">
          {isSeries(r) ? 'series · |Z| min' : 'parallel · |Z| peak'}
        </span>
        h {fig(r.h_r)} · {figUnit(r.f_hz, 'Hz', 4)} · |Z| {figUnit(r.z_peak_ohm, 'Ω')}
        {r.note && <span data-testid="scan-note" className="block whitespace-normal max-w-[28ch] text-muted">{r.note}</span>}
      </td>
      <td className="pr-3 align-top whitespace-nowrap tabular-nums">
        h {r.nearest_order} <span className="text-muted">({r.order_set})</span>
      </td>
      <td data-testid="scan-clearance" className="pr-3 align-top whitespace-nowrap tabular-nums">
        {figUnit(r.margin_h, 'h', 2)} · limit ±{figUnit(r.limit_h, 'h')}
      </td>
      <td className="align-top">
        <span className="inline-flex items-center gap-1.5">
          <VerdictChip verdict={chipOf(r.verdict)} word={chipOf(r.verdict) === 'unknown' ? 'Not judged' : undefined} />
          {r.assumed && <Tag tone="warn">assumed</Tag>}
        </span>
      </td>
    </tr>
  )
}

/** The scan's own failure text is an exception message, never shown: one sentence for every cause (UX-RULES-1122). */
export const SCAN_FAILED = 'The harmonic scan could not run for this campus. The sizing and checks above still stand.'

/** The legend and caption words, one source so the two never drift (UX (55) note 5). */
export const OVERLAY_WORDS = {
  without: 'without filter', with: 'with filter',
  clearance: (limit: number) => `clearance ±${fig(limit)} h`,
}

function LegendSwatch({ kind }: { kind: 'without' | 'with' | 'clearance' }) {
  return (
    <svg width="22" height="10" aria-hidden className="shrink-0">
      {kind === 'clearance'
        ? <rect x="2" y="1" width="18" height="8" fill="var(--color-warn)" fillOpacity="0.25" stroke="var(--color-warn)" strokeDasharray="3 2" />
        : <line x1="0" y1="5" x2="22" y2="5" stroke={kind === 'with' ? 'var(--color-text)' : 'var(--color-axis)'}
            strokeWidth={kind === 'with' ? 2 : 1.25} strokeDasharray={kind === 'without' ? '5 3' : undefined} />}
    </svg>
  )
}

export default function CampusHarmonicScanSection(
  { scan, filter }: { scan: HarmonicScan | null | undefined; filter?: HarmonicFilterResults | null },
) {
  const title = 'Harmonic impedance scan from the PCC (screening)'
  if (scan == null) {
    return (
      <PageSection title={title}>
        <p data-testid="scan-not-computed" className="px-4 py-3 text-[12px] text-muted">
          Not computed for this run. Rerun the study to add the scan.
        </p>
        <div className="px-4 pb-3"><CampusHarmonicFilterBlock filter={filter} /></div>
      </PageSection>
    )
  }
  if (scan.error !== undefined) {
    return (
      <PageSection title={title}>
        <p data-testid="scan-error" className={`px-4 py-3 text-[12px] ${scan.error === NOT_CALCULATED ? 'text-muted' : 'text-warn'}`}>
          {scan.error === NOT_CALCULATED ? scan.error : SCAN_FAILED}
        </p>
        <div className="px-4 pb-3"><CampusHarmonicFilterBlock filter={filter} /></div>
      </PageSection>
    )
  }
  const hMax = scan.envelope.length ? scan.envelope[scan.envelope.length - 1].h : 50
  const orders = characteristicOrders(hMax)
  const shown = scan.resonance.filter(hasFigures)
  const counts = scan.resonance_counts
  const found = counts?.found ?? shown.length
  // The row for positions that were not scanned says its note in full: not a second time below.
  const said = new Set(scan.resonance.filter(r => !hasFigures(r)).map(r => r.note))
  const notes = scan.notes.filter(n => !said.has(n))
  const inside = counts?.inside ?? scan.resonance.filter(r => r.verdict === 'flag').length
  // The chosen set's envelope drawn over the scan's: only a chosen set has one (an indicative best has none).
  const withFilter = filter && chosenRow(filter) && filter.envelope.length > 0 ? filter.envelope : null
  const open = counts?.open ?? scan.resonance.filter(r => chipOf(r.verdict) === 'unknown').length
  const flagged = scan.resonance.filter(r => r.verdict === 'flag')
  const data = scan.envelope.map(p => ({
    ...p, z_with_ohm: withFilter?.find(q => q.h === p.h)?.z_max_ohm ?? null,
  }))
  return (
    <PageSection title={title}
      hint={scan.resonance.length
        ? `${found} ${found === 1 ? 'resonance' : 'resonances'} · ${inside} inside the clearance${open ? ` · ${open} not judged` : ''}`
        : 'no resonance found'}>
      <div className="px-4 py-3 flex flex-col gap-2">
        <div data-testid="scan-legend" className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted">
          {withFilter && <span className="inline-flex items-center gap-1.5"><LegendSwatch kind="without" />{OVERLAY_WORDS.without}</span>}
          {withFilter && <span className="inline-flex items-center gap-1.5"><LegendSwatch kind="with" />{OVERLAY_WORDS.with}</span>}
          {flagged.length > 0 && (
            <span className="inline-flex items-center gap-1.5"><LegendSwatch kind="clearance" />{OVERLAY_WORDS.clearance(scan.limit_h)}</span>
          )}
        </div>
        <div data-testid="scan-chart" className="h-[220px]">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 18, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid {...CHART_GRID} />
              <XAxis dataKey="h" type="number" domain={[1, hMax]} ticks={orders} {...CHART_AXIS}
                tickFormatter={(h: number) => `${h}`} />
              <YAxis {...CHART_AXIS} label={yAxisLabel('|Z| max over the cases (Ω)')} />
              <Tooltip {...CHART_TOOLTIP} labelFormatter={(h: number) => `h ${h}`}
                formatter={(v: number, name: string) => [`${fig(v)} Ω`, name === 'z_with_ohm' ? `|Z| ${OVERLAY_WORDS.with}` : withFilter ? `|Z| ${OVERLAY_WORDS.without}` : '|Z| max']} />
              {flagged.map((r, i) => (
                <ReferenceArea key={`c${i}`} x1={r.nearest_order - r.limit_h} x2={r.nearest_order + r.limit_h}
                  fill="var(--color-warn)" fillOpacity={0.18} stroke="var(--color-warn)" strokeDasharray="3 2" strokeOpacity={0.6} />
              ))}
              {orders.map(h => (
                <ReferenceLine key={h} x={h} stroke="var(--color-axis)" strokeDasharray="1 3" strokeWidth={1} />
              ))}
              <Line type="monotone" dataKey="z_max_ohm" dot={false} isAnimationActive={false}
                stroke={withFilter ? 'var(--color-axis)' : 'var(--color-text)'} strokeWidth={1.25}
                strokeDasharray={withFilter ? '5 3' : undefined} />
              {withFilter && (
                <Line type="monotone" dataKey="z_with_ohm" dot={false} isAnimationActive={false} connectNulls
                  stroke="var(--color-text)" strokeWidth={2} />
              )}
              {shown.map((r, i) => (
                <ReferenceDot key={i} x={r.h_r} y={r.z_peak_ohm} r={3.5}
                  fill={isSeries(r) ? 'none' : dotColour(r)}
                  stroke={isSeries(r) ? dotColour(r) : 'none'} strokeWidth={1.5} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
        <p data-testid="scan-caption" className="text-[11px] text-muted">
          Dotted lines: the characteristic orders 6k±1 (5, 7, 11, 13 …). Filled dots: parallel resonances (|Z| peaks).
          Rings: series resonances (|Z| minima). Amber: inside the clearance.
          {withFilter && <> Dashed line: {OVERLAY_WORDS.without}. Solid line: {OVERLAY_WORDS.with}.</>}
          {flagged.length > 0 && <> Dashed amber band: {OVERLAY_WORDS.clearance(scan.limit_h)} around the nearest order.</>}
          {' '}|Z| in Ω throughout.
        </p>
        {scan.resonance.length > 0 ? (<>
          <TableScroll>
            <table className="w-full text-[12px]">
              <thead>
                <tr className="text-left text-muted">
                  <th className="font-normal pr-3">Case</th><th className="font-normal pr-3">Resonance</th>
                  <th className="font-normal pr-3">Nearest order</th><th className="font-normal pr-3">Clearance</th>
                  <th className="font-normal">Verdict</th>
                </tr>
              </thead>
              <tbody>
                {scan.resonance.map((r, i) => <ResonanceRow key={i} r={r} />)}
              </tbody>
            </table>
          </TableScroll>
          {(counts?.more ?? 0) > 0 && (
            <p data-testid="scan-more" className="text-[11px] text-muted">
              {counts!.more.toLocaleString('en-US')} more {counts!.more === 1 ? 'row is' : 'rows are'} not shown.
              Rows inside the clearance are kept first, then rows not judged.
            </p>
          )}
        </>) : (
          <p data-testid="scan-none" className="text-[12px] text-muted">
            No parallel or series resonance up to h {fig(hMax)} in any case.
          </p>
        )}
        <div data-testid="scan-limit" className="text-[11px] text-muted flex items-start gap-1.5">
          {scan.clause
            ? <><Tag tone={scan.limit_source === 'code' ? 'accent' : 'warn'}>{scan.limit_source}</Tag>
              <span>Clearance ±{fig(scan.limit_h)}&nbsp;h: {scan.clause}</span></>
            : <><Tag tone="warn">assumed</Tag>
              <span>The grid code sets no resonance clearance, so the screen takes ±{fig(scan.limit_h)}&nbsp;h.</span></>}
        </div>
        {notes.length > 0 && (
          <p data-testid="scan-notes" className="text-[11px] text-muted">{notes.map(n => n.replace(/\.$/, '')).join('. ')}.</p>
        )}
        <CampusHarmonicFilterBlock filter={filter} />
        <details className="text-[11px] text-muted">
          <summary className="cursor-pointer">Basis: {scan.label}</summary>
          <ul className="list-disc pl-4 mt-1">
            {scan.basis.map(b => <li key={b}>{b}</li>)}
          </ul>
        </details>
      </div>
    </PageSection>
  )
}
