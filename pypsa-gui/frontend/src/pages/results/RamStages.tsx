// E4-55: a plan built in stages has a diagram and a failure table for every stage. The worst
// one leads; this list shows them all, and a click shows another stage's tables.
import { money } from '../../utils/money'
import { assetLabel, sentenceStart } from './investment/financeModel'
import type { FmecaPayload, RamStage } from './FmecaSection'

export const STAGE_HEADERS = [
  'Period', 'Years', 'Critical peak (MW)', 'Downtime (h per year)', 'Single points of failure',
] as const

/** The payload with one stage's figures in place of the worst stage's. */
export function atStage(data: FmecaPayload, stage: RamStage['stage'] | null): FmecaPayload {
  const s = data.stages?.find(x => x.stage === stage && !x.refused)
  return s ? { ...data, ...s } as FmecaPayload : data
}

const FOLD_AFTER = 5
/** “A”, “B” and “C”; past five names, five and the count of the others. */
function named(list: string[]): string {
  const q = list.map(x => `“${x}”`)
  if (q.length === 1) return q[0]
  const head = q.slice(0, Math.min(FOLD_AFTER, q.length - 1))
  return `${head.join(', ')} and ${q.length > FOLD_AFTER ? `${q.length - FOLD_AFTER} more` : q[q.length - 1]}`
}

/** What a stage's figures leave out of the saved common-cause groups. The files word it in `_cut_groups`
 *  (`fmea_sweep_runner.py`), with every name. */
export function groupLines({ stage, common_cause_not_applied: left = [], common_cause_partial: partial = [] }: RamStage): string[] {
  const out = []
  if (left.length > 0) {
    out.push(`Common-cause group${left.length > 1 ? 's' : ''} not counted in ${stage}, because fewer than two members `
      + `are in the period's reliability diagram: ${named(left)}.`)
  }
  for (const { group, not_in_diagram: gone } of partial.slice(0, FOLD_AFTER)) {
    out.push(`In ${stage}, common-cause group “${group}” is counted without ${named(gone.map(m => sentenceStart(assetLabel(m))))}, `
      + `which ${gone.length > 1 ? 'are' : 'is'} not in the period's reliability diagram.`)
  }
  const more = partial.length - FOLD_AFTER
  if (more > 0) out.push(`${more} more group${more > 1 ? 's are' : ' is'} counted without some members.`)
  return out
}

/** The groups the shown stage cuts; when another stage cuts one too, which stages do. */
function CutGroups({ data, shown }: { data: FmecaPayload; shown: RamStage['stage'] }) {
  const cut = (data.stages ?? []).filter(s => s.common_cause_not_applied || s.common_cause_partial)
  if (cut.length === 0) return null
  return (
    <div className="mt-1 text-[11px] text-text" data-testid="ram-groups-cut">
      {cut.some(s => s.stage !== shown) && <p>{data.common_cause_text} Choose a period to see which.</p>}
      {cut.filter(s => s.stage === shown).flatMap(groupLines).map(line => <p key={line}>{line}</p>)}
    </div>
  )
}

const cell = 'py-1 pr-3 align-top'
const fig = `${cell} text-right font-mono tabular-nums`

export function RamStages({ data, shown, onShow }: {
  data: FmecaPayload; shown: RamStage['stage']; onShow: (stage: RamStage['stage']) => void
}) {
  if (!data.stages) return null
  return (
    <div className="mb-2 overflow-x-auto" data-testid="ram-stages">
      <p className="mb-1 text-[11px] text-text">
        The figures below are for {shown}{shown === data.stage ? ', the period with the most downtime' : ''}. Choose a period to see its own.
      </p>
      <table className="text-[10.5px]">
        <thead><tr>{STAGE_HEADERS.map((h, i) => (
          <th key={h} scope="col" className={`${cell} font-medium text-muted whitespace-nowrap ${i ? 'text-right' : 'text-left'}`}>{h}</th>))}</tr></thead>
        <tbody>
          {data.stages.map(s => (
            <tr key={s.stage} className="border-t border-border">
              <th scope="row" className={`${cell} text-left font-normal whitespace-nowrap`}>
                {s.refused ? s.stage : (
                  <button type="button" aria-pressed={s.stage === shown} onClick={() => onShow(s.stage)}
                    className={`text-link underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)] ${s.stage === shown ? 'font-semibold' : ''}`}>
                    {s.stage}
                  </button>)}
                {s.stage === data.stage && <span className="ml-1 text-muted">worst</span>}
              </th>
              <td className={fig}>{s.years}</td>
              {s.refused ? <td colSpan={3} className={`${cell} text-muted`}>No diagram. {s.refused}</td> : (
                <>
                  <td className={fig}>{s.critical_peak_mw?.toFixed(1)}</td>
                  <td className={fig}>{s.downtime_h_per_year?.toFixed(1)}</td>
                  <td className={fig}>{s.spofs?.length}</td>
                </>)}
            </tr>))}
        </tbody>
      </table>
      <CutGroups data={data} shown={shown} />
    </div>
  )
}

/** A sum of money in a cell; a small effect must not look like none. */
export const euros = (v: number) => (v > 0 && v < 1 ? 'under € 1' : money(v, 'EUR'))

/** Expert: every failure mode's criticality in each period and over the plan. */
export function DamageByStage({ data }: { data: FmecaPayload }) {
  if (!data.stages || !data.damage_by_stage || data.voll_eur_per_mwh === null) return null
  return (
    <details className="mt-2" data-testid="damage-by-stage">
      <summary className="cursor-pointer text-[10.5px] text-text">Criticality in each period and over the plan</summary>
      <div className="mt-1 overflow-x-auto">
        <table className="text-[10.5px] min-w-max">
          <thead><tr className="text-muted">
            <th scope="col" className={`${cell} text-left font-medium`}>Element</th>
            <th scope="col" className={`${cell} text-left font-medium`}>Failure mode</th>
            {data.stages.map(s => <th key={s.stage} scope="col" className={`${cell} text-right font-medium`}>{s.stage} (€ per year)</th>)}
            <th scope="col" className={`${cell} text-right font-medium`}>Over the plan (€)</th>
          </tr></thead>
          <tbody>
            {data.damage_by_stage.map(m => (
              <tr key={m.mode_id} className="border-t border-border">
                <th scope="row" className={`${cell} text-left font-normal`}>{sentenceStart(assetLabel(m.name))}</th>
                <td className={cell}>{m.failure_mode}</td>
                {m.eur_per_year.map((e, i) => e === null
                  ? <td key={i} className={`${cell} text-right text-muted`}>{data.stages![i].refused ? 'No diagram' : 'Not in this period'}</td>
                  : <td key={i} className={fig}>{euros(e)}</td>)}
                <td className={fig}>{m.total_eur === null ? '' : euros(m.total_eur)}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-[9.5px] text-muted">{data.damage_text}</p>
    </details>
  )
}
