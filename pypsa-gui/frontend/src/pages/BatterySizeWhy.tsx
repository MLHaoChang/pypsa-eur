// DC chain 19 PR 3: "Battery size and why", the four-stage BESS requirement of each design intent in the latest
// intent comparison (GET .../bess-requirement). Guided: one row per quantity with its value, binding stage and
// reason. Expert: every stage's drivers too. Thin: every number is the backend's; a quantity that is not sized
// reads "not sized: <reason>.", never 0 or a dash. Stage names are plain words; engine identifiers stay in the
// Source column (UX 2 plan asks).
import { useQuery } from '@tanstack/react-query'
import {
  bessRequirementApi, isRefused, type BessDriver, type BessGroup, type BessGroupTable, type BessIntentRow,
  type BessQuantityKey, type BessTable,
} from '../api/bessRequirement'
import type { IntentJob, Outcome } from '../api/intentComparison'
import { DESIGN_INTENTS } from '../api/intentComparison'
import { Tag } from '../components/PageKit'
import { useUIStore } from '../store/uiStore'
import { OUTCOME_WORDS, REL_LABELS } from './IntentComparisonSection'

export const GROUP_WORDS: Record<BessGroup, string> = { load_side: 'Load side', generation_side: 'Generation side' }
export const STAGE_WORDS: Record<number, string> = { 1: 'Power', 2: 'Energy', 3: 'Inverter', 4: 'Availability' }
const QUANTITY_ORDER: BessQuantityKey[] = ['power_mw', 'energy_mwh', 'inverter_mva', 'strings']
// The section's own row-state words (its Progress map).
const STATE_WORDS: Record<string, string> = { queued: 'Queued.', running: 'Running.' }
export const RUN_AGAIN = 'Run again to see the figures.'

/** Drivers whose backend label carries engine notation get plain words; the rest keep the backend's label. */
const DRIVER_WORDS: Record<string, string> = {
  active_power: 'Active power from the power stage',
  availability_target: 'Availability target from the study basis',
  duration: "Minimum storage duration of the group's battery technology",
  smoothing_power: 'Smoothing power floor',
  smoothing_energy: 'Smoothing energy floor',
}
export const driverLabel = (d: BessDriver) => DRIVER_WORDS[d.name] ?? d.label.replace(/ x /g, ' × ')
/** The basis in words; any formula moves to the Source column. */
export const driverBasis = (d: BessDriver) => (d.basis == null ? '' : d.basis.startsWith('usable') ? 'usable energy' : d.basis)
export const driverSource = (d: BessDriver) => {
  const src = /^stage \d$/.test(d.source) ? `${STAGE_WORDS[Number(d.source.slice(6))]} stage` : plainRefs(d.source)
  return d.basis != null && d.basis.includes(':') ? `${src} · ${d.basis.slice(d.basis.indexOf(':') + 1).trim()}` : src
}

/** One sentence: internal references ("(issue 17)", "(DC chain 07)", "(AS-03)") dropped, a final period added. */
const plainRefs = (s: string) => s.replace(/\s*\((?:issue \d+|DC chain \d+|AS-\d+)\)/g, '')
  .replace(/\bsidecars\b/g, 'settings').replace(/\bsidecar\b/g, 'settings')
/** A standalone line: a sentence with its first letter capitalised. */
export const Sentence = (s: string) => { const t = sentence(s); return t.charAt(0).toUpperCase() + t.slice(1) }
export function sentence(s: string): string {
  const t = plainRefs(s)
    .replace(/\bat q = /g, 'at a per-string unavailability of ').trim()
  return /[.!?]$/.test(t) ? t : `${t}.`
}
/** An engine refusal opens with the field's label, never its request key. */
export function refusalWords(s: string): string {
  return sentence(s.replace(/^string_reliability\.q\b/, REL_LABELS.q)
    .replace(/^string_reliability\.mttr_hours\b/, REL_LABELS.mttr)
    .replace(/^string_reliability\.source\b/, REL_LABELS.source))
}
/** One decimal, or two significant digits below 1 so a small sized value never reads as 0. */
export const num = (v: number, unit: string) =>
  unit === 'strings' ? `${Math.round(v)} ${v === 1 ? 'string' : 'strings'}`
    : `${v !== 0 && Math.abs(v) < 1 ? v.toPrecision(2) : v.toFixed(1)} ${unit}`
const intentLabel = (id: string) => DESIGN_INTENTS.find(i => i.id === id)?.label ?? ''

/** `sentSource`: the reliability source this page sent with the run (the job record does not hold it); null when
 *  none was sent or the page was reloaded since. */
export default function BatterySizeWhy({ name, job, sentSource = null }: { name: string; job: IntentJob; sentSource?: string | null }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  // Refetch as the run moves: a new job, a status change, or another intent's row arriving.
  const req = useQuery({
    queryKey: ['bessRequirement', name, job.job_id, job.status, job.rows.length],
    queryFn: () => bessRequirementApi.get(name), retry: false, staleTime: 30_000,
  })
  // A payload of another run than the one shown is not this run's: treat it as not read yet.
  const data = req.data && job.job_id && req.data.job_id !== job.job_id ? undefined : req.data
  const otherRun = req.data != null && data === undefined
  const source = sentSource
  // Intents the run holds but has not finished: their state comes from the job's own progress.
  const done = new Set((data?.intents ?? []).map(r => r.intent))
  const pending = Object.entries(job.progress).filter(([i, st]) => st !== 'done' && !done.has(i))
  const stale = data?.out_of_date ?? []
  return (
    <div className="space-y-2" data-testid="bess-why">
      <h4 className="text-[12px] font-semibold">Battery size and why</h4>
      {req.isError && <p className="text-[11px] text-danger" role="alert" data-testid="bess-why-error">
        The battery size could not be read. Try again in a moment.</p>}
      {otherRun && <p className="text-[11px] text-muted" data-testid="bess-why-other-run">
        The battery size of this run is not read yet.</p>}
      {req.isSuccess && req.data == null && <p className="text-[11px] text-muted" data-testid="bess-why-none">
        No intent comparison has run since the app last started. Run one to size the battery.</p>}
      {data && <>
        {data.could_not_check.map((s, i) => (
          <p key={`c${i}`} className="text-[11px] text-warn" role="status" data-testid="bess-why-could-not-check">
            Could not check: {sentence(s)}</p>))}
        {stale.map((s, i) => (
          <p key={`o${i}`} className="text-[11px] text-warn" role="status" data-testid="bess-why-out-of-date">
            Out of date: {sentence(s)}{i === stale.length - 1 ? ` ${RUN_AGAIN}` : ''}</p>))}
        {[...data.intents].sort((a, b) => a.intent.localeCompare(b.intent)).map(r => (
          <IntentBlock key={r.intent} row={r} expert={expert} source={source} />))}
      </>}
      {pending.map(([i, st]) => (
        <p key={i} className="text-[11px] text-muted" data-testid={`bess-why-state-${i}`}>
          <span className="font-semibold">{i}.</span> {intentLabel(i)}. {STATE_WORDS[st] ?? st}</p>))}
    </div>
  )
}

/** Why an intent's row holds no table, in the section's own status words. */
function noTable(outcome: string | null): string {
  if (outcome === 'aborted') return `${OUTCOME_WORDS.aborted.text}. No battery size: the loop stopped before a result.`
  if (outcome === 'failed') return `${OUTCOME_WORDS.failed.text}. No battery size: the loop failed.`
  const w = outcome ? OUTCOME_WORDS[outcome as Outcome]?.text : undefined
  return `${w ? `${w}. ` : ''}No battery size: the loop solved no round.`
}

function IntentBlock({ row, expert, source }: { row: BessIntentRow; expert: boolean; source: string | null }) {
  const t = row.bess_requirement
  const head = <span><span className="font-semibold">{row.intent}.</span> <span className="text-muted">{intentLabel(row.intent)}</span></span>
  if (row.state) {
    return <p className="text-[11px] text-muted" data-testid={`bess-why-state-${row.intent}`}>{head}. {STATE_WORDS[row.state] ?? row.state}</p>
  }
  if (t == null) {
    return <p className="text-[11px] text-muted break-words" data-testid={`bess-why-notable-${row.intent}`}>{head}. {noTable(row.outcome)}</p>
  }
  if (isRefused(t)) {
    return <p className="text-[11px] text-danger break-words" data-testid={`bess-why-refused-${row.intent}`}>
      {head}. Not sized. {refusalWords(t.refused)}</p>
  }
  return (
    <div className="space-y-1" data-testid={`bess-why-intent-${row.intent}`}>
      <p className="text-[11px]">{head}</p>
      {t.notes.map((n, i) => <p key={i} className="text-[11px] text-muted" data-testid="bess-why-note">{Sentence(n)}</p>)}
      {(Object.keys(GROUP_WORDS) as BessGroup[]).map(g => (
        <GroupTable key={g} intent={row.intent} group={g} table={t.groups[g]} expert={expert} metric={t.site_metric} source={source} />))}
    </div>
  )
}

function GroupTable({ intent, group, table, expert, metric, source }: {
  intent: string; group: BessGroup; table: BessGroupTable; expert: boolean; metric: BessTable['site_metric']; source: string | null
}) {
  const id = `bess-why-${intent}-${group}`
  const a = table.availability
  return (
    <div className="overflow-x-auto pl-3" data-testid={id}>
      <p className="text-[11px] font-semibold">{GROUP_WORDS[group]}{table.units.length > 0 && expert &&
        <span className="font-normal text-muted"> · {table.units.length} {table.units.length === 1 ? 'battery' : 'batteries'} in the network</span>}</p>
      {table.note && <p className="text-[11px] text-muted" data-testid={`${id}-note`}>{Sentence(table.note)}</p>}
      <table className="w-full text-[11px]">
        <thead><tr className="text-left text-muted">
          <th className="pr-2">Quantity</th><th className="pr-2">Required</th><th className="pr-2">Binding stage</th>
          <th>Why</th>
        </tr></thead>
        <tbody>
          {QUANTITY_ORDER.map(k => {
            const q = table.quantities[k]
            const stage = table.stages.find(s => s.quantity === k)
            const binding = stage?.drivers.find(d => d.name === stage.binding)
            return (
              <tr key={k} className="align-top border-t border-border" data-testid={`${id}-${k}`}>
                <td className="py-1 pr-2">{q.label}</td>
                {q.status === 'not_sized' || q.value == null
                  ? <td className="py-1 pr-2 text-muted" colSpan={3} data-testid={`${id}-${k}-not-sized`}>
                      not sized: {sentence(q.reason ?? 'no stage set a value')}
                      {/* The source the run took stays visible where stage 4 had it but could not size (UX 2 ask 3). */}
                      {k === 'strings' && source && table.stages[3]?.drivers.length > 0 && (
                        <span data-testid={`${id}-strings-source`}> Reliability source: <span
                          className={source === 'placeholder' || source === 'assumed' ? 'text-warn font-semibold' : ''}>{source}</span>.</span>)}</td>
                  : <>
                    <td className="py-1 pr-2 font-mono whitespace-nowrap">{num(q.value, q.unit)}
                      {q.short && q.held != null && q.shortfall != null && (
                        <div className="text-warn font-sans whitespace-normal" data-testid={`${id}-${k}-short`}>
                          needs {num(q.value, q.unit)} · network holds {num(q.held, q.unit)} · short {num(q.shortfall, q.unit)}</div>)}
                    </td>
                    <td className="py-1 pr-2">{q.binding_stage != null ? STAGE_WORDS[q.binding_stage] : ''}</td>
                    <td className="py-1">{q.binding_stage === stage?.stage
                      ? (binding ? driverLabel(binding) : '')
                      : 'The strings the availability stage needs raise it.'}</td>
                  </>}
              </tr>
            )
          })}
          {a && (
            <tr className="align-top border-t border-border" data-testid={`${id}-availability`}>
              <td className="py-1 pr-2">{a.label}</td>
              <td className="py-1 pr-2 font-mono whitespace-nowrap">{a.value_pct.toFixed(4)} %</td>
              <td className="py-1 pr-2">{STAGE_WORDS[4]}</td>
              <td className="py-1">
                <Tag tone={a.meets_target ? 'ok' : 'err'}>{a.meets_target ? 'meets' : 'below'} target {a.target_pct.toFixed(4)} %</Tag>
                {' '}{a.strings} strings where {a.k} carry the load.
                <div data-testid={`${id}-source`}>Reliability source: <span className={a.indicative || a.reliability_source === 'assumed' ? 'text-warn font-semibold' : ''}>{a.reliability_source}</span>.</div>
                {a.verdict_note && <div className="text-warn" data-testid={`${id}-indicative`}>{Sentence(a.verdict_note)}</div>}
                <div className="text-muted" data-testid={`${id}-subsystem`}>{Sentence(a.note)}</div>
              </td>
            </tr>)}
        </tbody>
      </table>
      {expert && <Drivers id={id} table={table} metric={metric} />}
    </div>
  )
}

/** Expert: each stage with every driver, its value, basis and source; the binding one is marked. */
function Drivers({ id, table, metric }: { id: string; table: BessGroupTable; metric: BessTable['site_metric'] }) {
  const a = table.availability
  return (
    <div className="mt-1 space-y-1" data-testid={`${id}-drivers`}>
      <p className="text-[11px] text-muted" data-testid={`${id}-binds-key`}>Binds marks the driver that sets the stage's value.</p>
      <table className="w-full text-[11px]">
        <thead><tr className="text-left text-muted">
          <th className="pr-2">Stage</th><th className="pr-2">Driver</th><th className="pr-2">Value</th>
          <th className="pr-2">Basis</th><th>Source</th>
        </tr></thead>
        <tbody>
          {table.stages.map(s => (s.drivers.length === 0
            ? <tr key={s.stage} className="border-t border-border" data-testid={`${id}-stage-${s.stage}`}>
                <td className="py-1 pr-2">{STAGE_WORDS[s.stage]}</td>
                <td className="py-1 text-muted" colSpan={4}>not sized: {sentence(s.reason ?? 'no stage set a value')}</td></tr>
            : s.drivers.map((d, i) => (
              <tr key={`${s.stage}-${d.name}`} className="align-top border-t border-border" data-testid={`${id}-stage-${s.stage}-${d.name}`}>
                <td className="py-1 pr-2">{i === 0 ? STAGE_WORDS[s.stage] : ''}</td>
                <td className="py-1 pr-2">{driverLabel(d)}{d.name === s.binding && <> <Tag tone="neutral">binds</Tag></>}</td>
                <td className="py-1 pr-2 font-mono whitespace-nowrap">{num(d.value, d.unit)}</td>
                <td className="py-1 pr-2">{driverBasis(d)}</td>
                <td className="py-1 font-mono text-muted">{driverSource(d)}</td>
              </tr>))
          ))}
        </tbody>
      </table>
      {table.stages.filter(s => s.drivers.length > 0 && s.status === 'not_sized').map(s => (
        <p key={s.stage} className="text-[11px] text-muted" data-testid={`${id}-stage-${s.stage}-reason`}>
          {STAGE_WORDS[s.stage]} not sized: {sentence(s.reason ?? 'no stage set a value')}</p>))}
      {a && (
        <p className="text-[11px] text-muted" data-testid={`${id}-target-basis`}>
          Downtime: {a.downtime_minutes_per_year.toFixed(1)} minutes per year.
          {a.target_basis && <> Target from the study basis: {a.target_basis.label.toLowerCase()} {a.target_basis.value} {a.target_basis.unit}.</>}</p>)}
    </div>
  )
}
