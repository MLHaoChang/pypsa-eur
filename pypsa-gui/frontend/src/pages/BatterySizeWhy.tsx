// DC chain 19 PR 3: "Battery size and why", the four-stage BESS requirement of each design intent in the latest
// intent comparison (GET .../bess-requirement). Guided: one row per quantity with its value, binding stage and
// reason. Expert: every stage's drivers too. Thin: every number and sentence is the backend's; a quantity that is
// not sized reads "not sized" with its reason, never 0.
import { useQuery } from '@tanstack/react-query'
import {
  bessRequirementApi, isRefused, type BessGroup, type BessGroupTable, type BessIntentRow, type BessQuantityKey,
  type BessTable,
} from '../api/bessRequirement'
import type { IntentJob } from '../api/intentComparison'
import { DESIGN_INTENTS } from '../api/intentComparison'
import { Tag } from '../components/PageKit'
import { useUIStore } from '../store/uiStore'

export const GROUP_WORDS: Record<BessGroup, string> = { load_side: 'Load side', generation_side: 'Generation side' }
export const STAGE_WORDS: Record<number, string> = { 1: 'power', 2: 'energy', 3: 'inverter', 4: 'availability' }
const QUANTITY_ORDER: BessQuantityKey[] = ['power_mw', 'energy_mwh', 'inverter_mva', 'strings']
const STATE_WORDS: Record<string, string> = { queued: 'queued', running: 'running' }

const fmt = (v: number, d = 2) => v.toLocaleString(undefined, { maximumFractionDigits: d })
const stageWord = (n: number) => `stage ${n} (${STAGE_WORDS[n] ?? n})`
const intentLabel = (id: string) => DESIGN_INTENTS.find(i => i.id === id)?.label ?? ''

export default function BatterySizeWhy({ name, job }: { name: string; job: IntentJob }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  // Refetch as the run moves: a new job, a status change, or another intent's row arriving.
  const req = useQuery({
    queryKey: ['bessRequirement', name, job.job_id, job.status, job.rows.length],
    queryFn: () => bessRequirementApi.get(name), retry: false, staleTime: 30_000,
  })
  const data = req.data
  // Intents the run holds but has not finished: their state comes from the job's own progress.
  const done = new Set((data?.intents ?? []).map(r => r.intent))
  const pending = Object.entries(job.progress).filter(([i, st]) => st !== 'done' && !done.has(i))
  return (
    <div className="space-y-2" data-testid="bess-why">
      <h4 className="text-[12px] font-semibold">Battery size and why</h4>
      {req.isError && <p className="text-[11px] text-danger" role="alert" data-testid="bess-why-error">
        The battery requirement could not be read.</p>}
      {req.isSuccess && data == null && <p className="text-[11px] text-muted" data-testid="bess-why-none">
        No intent comparison in this server session: run one to size the battery.</p>}
      {data && <>
        {data.could_not_check.map((s, i) => (
          <p key={`c${i}`} className="text-[11px] text-warn" role="status" data-testid="bess-why-could-not-check">
            Could not check: {s}</p>))}
        {data.out_of_date.map((s, i) => (
          <p key={`o${i}`} className="text-[11px] text-warn" role="status" data-testid="bess-why-out-of-date">
            Out of date: {s}</p>))}
        {[...data.intents].sort((a, b) => a.intent.localeCompare(b.intent)).map(r => (
          <IntentBlock key={r.intent} row={r} expert={expert} />))}
      </>}
      {pending.map(([i, st]) => (
        <p key={i} className="text-[11px] text-muted" data-testid={`bess-why-state-${i}`}>
          <span className="font-semibold">{i}.</span> {intentLabel(i)}: {STATE_WORDS[st] ?? st}</p>))}
    </div>
  )
}

function IntentBlock({ row, expert }: { row: BessIntentRow; expert: boolean }) {
  const t = row.bess_requirement
  const head = <span><span className="font-semibold">{row.intent}.</span> <span className="text-muted">{intentLabel(row.intent)}</span></span>
  if (row.state) {
    return <p className="text-[11px] text-muted" data-testid={`bess-why-state-${row.intent}`}>{head}: {STATE_WORDS[row.state] ?? row.state}</p>
  }
  if (t == null) {
    return <p className="text-[11px] text-muted" data-testid={`bess-why-notable-${row.intent}`}>
      {head}: no table, this intent's loop solved no round, or was stopped or failed.</p>
  }
  if (isRefused(t)) {
    return <p className="text-[11px] text-danger" data-testid={`bess-why-refused-${row.intent}`}>{head}: not sized: {t.refused}</p>
  }
  return (
    <div className="space-y-1" data-testid={`bess-why-intent-${row.intent}`}>
      <p className="text-[11px]">{head}</p>
      {t.notes.map((n, i) => <p key={i} className="text-[11px] text-muted" data-testid="bess-why-note">{n}</p>)}
      {(Object.keys(GROUP_WORDS) as BessGroup[]).map(g => (
        <GroupTable key={g} intent={row.intent} group={g} table={t.groups[g]} expert={expert} metric={t.site_metric} />))}
    </div>
  )
}

function GroupTable({ intent, group, table, expert, metric }: {
  intent: string; group: BessGroup; table: BessGroupTable; expert: boolean; metric: BessTable['site_metric']
}) {
  const id = `bess-why-${intent}-${group}`
  const a = table.availability
  return (
    <div className="overflow-x-auto pl-3" data-testid={id}>
      <p className="text-[11px] font-semibold">{GROUP_WORDS[group]}{table.units.length > 0 && expert &&
        <span className="font-normal text-muted"> · {table.units.join(', ')}</span>}</p>
      {table.note && <p className="text-[11px] text-muted" data-testid={`${id}-note`}>{table.note}</p>}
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
                  ? <td className="py-1 pr-2" colSpan={3}><Tag tone="neutral">not sized</Tag> {q.reason}</td>
                  : <>
                    <td className="py-1 pr-2 font-mono">{fmt(q.value)} {q.unit}
                      {q.short && q.held != null && q.shortfall != null && (
                        <div className="text-warn font-sans" data-testid={`${id}-${k}-short`}>
                          the network holds {fmt(q.held)} {q.unit}: short by {fmt(q.shortfall)} {q.unit}</div>)}
                    </td>
                    <td className="py-1 pr-2">{q.binding_stage != null ? stageWord(q.binding_stage) : ''}</td>
                    <td className="py-1">{q.binding_stage === stage?.stage
                      ? (binding ? binding.label : '')
                      : 'the strings stage 4 needs for availability raise it'}</td>
                  </>}
              </tr>
            )
          })}
          {a && (
            <tr className="align-top border-t border-border" data-testid={`${id}-availability`}>
              <td className="py-1 pr-2">{a.label}</td>
              <td className="py-1 pr-2 font-mono">{fmt(a.value_pct, 4)} %</td>
              <td className="py-1 pr-2">{stageWord(4)}</td>
              <td className="py-1">
                <Tag tone={a.meets_target ? 'ok' : 'err'}>{a.meets_target ? 'meets' : 'below'} target {fmt(a.target_pct, 4)} %</Tag>
                {' '}{a.strings} strings for {a.k} needed, reliability {a.reliability_source}
                {a.verdict_note && <div className="text-warn" data-testid={`${id}-indicative`}>{a.verdict_note}</div>}
                <div className="text-muted" data-testid={`${id}-subsystem`}>{a.note}</div>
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
      <table className="w-full text-[11px]">
        <thead><tr className="text-left text-muted">
          <th className="pr-2">Stage</th><th className="pr-2">Driver</th><th className="pr-2">Value</th>
          <th className="pr-2">Basis</th><th>Source</th>
        </tr></thead>
        <tbody>
          {table.stages.map(s => (s.drivers.length === 0
            ? <tr key={s.stage} className="border-t border-border" data-testid={`${id}-stage-${s.stage}`}>
                <td className="py-1 pr-2">{stageWord(s.stage)}</td>
                <td className="py-1" colSpan={4}><Tag tone="neutral">not sized</Tag> {s.reason}</td></tr>
            : s.drivers.map((d, i) => (
              <tr key={`${s.stage}-${d.name}`} className="align-top border-t border-border" data-testid={`${id}-stage-${s.stage}-${d.name}`}>
                <td className="py-1 pr-2">{i === 0 ? stageWord(s.stage) : ''}</td>
                <td className="py-1 pr-2">{d.label}{d.name === s.binding && <> <Tag tone="accent">binds</Tag></>}</td>
                <td className="py-1 pr-2 font-mono">{fmt(d.value)} {d.unit}</td>
                <td className="py-1 pr-2">{d.basis ?? ''}</td>
                <td className="py-1">{d.source}</td>
              </tr>))
          ))}
        </tbody>
      </table>
      {table.stages.filter(s => s.drivers.length > 0 && s.status === 'not_sized').map(s => (
        <p key={s.stage} className="text-[11px] text-muted" data-testid={`${id}-stage-${s.stage}-reason`}>
          {stageWord(s.stage)}: not sized: {s.reason}</p>))}
      {a && (
        <p className="text-[11px] text-muted" data-testid={`${id}-target-basis`}>
          {a.downtime_minutes_per_year.toLocaleString(undefined, { maximumFractionDigits: 1 })} downtime minutes per year.
          {a.target_basis && <> Target from the study basis: {a.target_basis.label} {fmt(a.target_basis.value)} {a.target_basis.unit}.</>}
          {' '}Cited, not redefined: {metric.label}.</p>)}
    </div>
  )
}
