// "My view" (site-commercial-ux 15, K5): one party's own cash against BAU, read
// from the same report as "NPV by party". The NPV and its reason come from
// `party_npv` (no second calculation); the lines are the report's cashflow
// lines whose counterparty is the party, seen from the party's side.
import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { commercialApi, type DesignerContext } from '../../../api/commercial'
import type { CashflowLine, InvestmentCaseReportPayload } from '../../../api/types'
import { useUIStore } from '../../../store/uiStore'
import { displayName } from '../../../utils/displayName'
import { nk } from '../../../utils/queryKeys'
import { signedChange, signedMoney } from '../../../utils/money'
import { streamLabel } from '../../commercial/splitsModel'
import { InputsLink } from '../commercialResults'
import { streamWords } from './businessCaseWords'
import { payloadOf, reportCurrency } from './financeModel'
import { partyNpvRows, partyReasonFix, partyReasonWords, roundedNpv } from './PartyNpv'
import PartyScenarios from './PartyScenarios'

type Items = Pick<DesignerContext, 'tariff_items'>

export interface PartyLineRow {
  label: string
  withDesign: number
  bau: number
  change: number
}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase()

/** A line with no tariff item. An `energy_import` line without one is a grid-side
 *  generator's commodity cost (participants.py, `opex:<tag>` source): a cashflow of
 *  the party that no bill item charges, so it says so beside the "Energy bill" line. */
const lineStreamLabel = (l: CashflowLine) =>
  l.value_stream === 'energy_import' ? `${streamWords(l.value_stream)}, outside the bill` : streamWords(l.value_stream)

/** The party's lines by stream, from its side (the owner's sign flipped). The
 *  report negates the counterfactual's lines, so a line's `counterfactual:`
 *  amount is already the party's BAU cash; the rest is the cash with the design. */
export function partyLineRows(lines: CashflowLine[] | undefined, party: string,
                              ctx?: Items): PartyLineRow[] {
  const byLabel = new Map<string, PartyLineRow>()
  for (const l of lines ?? []) {
    if (!same(l.counterparty, party) || !Number.isFinite(l.amount)) continue
    const label = l.tariff_item ? streamLabel(`bill:${l.tariff_item}`, ctx) : lineStreamLabel(l)
    const row = byLabel.get(label) ?? { label, withDesign: 0, bau: 0, change: 0 }
    if (l.provenance?.source?.startsWith('counterfactual:')) row.bau += l.amount
    else row.withDesign -= l.amount
    byLabel.set(label, row)
  }
  return [...byLabel.values()]
    .map(r => ({ ...r, change: r.withDesign - r.bau }))
    .sort((a, b) => a.label.localeCompare(b.label))
}

export function PartyViewBlock({ report }: { report: InvestmentCaseReportPayload }) {
  const project = useUIStore(s => s.currentProject)
  const vf = useQuery({ queryKey: nk(project, 'value_flows', 'state'),
                        queryFn: () => commercialApi.getValueFlows(), retry: false })
  const designer = useQuery({ queryKey: nk(project, 'value_flows', 'designer'),
                              queryFn: () => commercialApi.getDesigner(), retry: false })
  const names: Record<string, string> = {}
  for (const p of vf.data?.value_flows?.participants ?? []) {
    if (p && typeof p.id === 'string' && typeof p.name === 'string' && p.name.trim()) names[p.id] = p.name
  }
  return <PartyView report={report} names={names} items={designer.data}
                    scenarios={(party, currency) => <PartyScenarios party={party} currency={currency} />} />
}

export default function PartyView({ report, names = {}, items, scenarios }: {
  report: InvestmentCaseReportPayload
  names?: Record<string, string>
  items?: Items
  /** The scenario columns for the chosen party; the block mounts them with their own fetch. */
  scenarios?: (party: string, currency: string | null) => ReactNode
}) {
  const rows = partyNpvRows(report)
  const [chosen, setChosen] = useState<string | null>(null)
  if (rows.length === 0) return null
  const ownerRaw = payloadOf(report, 'participants').owner
  const owner = typeof ownerRaw === 'string' ? ownerRaw : null
  const nameOf = (id: string) => displayName(names[id] ?? id)
  const row = rows.find(r => r.participant === chosen) ?? rows[0]
  const showOwner = owner !== null && chosen === owner
  const currency = reportCurrency(report)
  const lines = partyLineRows(report.cashflow_lines, row.participant, items)
  const fmtLevel = (v: number) => signedMoney(roundedNpv(v), currency)
  const fmtChange = (v: number) => signedChange(roundedNpv(v), currency)
  const fix = partyReasonFix(row.reason)
  return (
    <section aria-labelledby="ic-party-view" className="space-y-1" data-testid="ic-party-view">
      <div className="flex items-center justify-between">
        <h4 id="ic-party-view" className="font-semibold">My view against the counterfactual</h4>
        <label className="flex items-center gap-1 text-muted">Party
          <select value={showOwner ? owner : row.participant} data-testid="ic-party-view-select"
                  onChange={e => setChosen(e.target.value)}>
            {rows.map(r => <option key={r.participant} value={r.participant}>
              {nameOf(r.participant)}</option>)}
            {owner !== null && <option value={owner}>{nameOf(owner)} (owner)</option>}
          </select>
        </label>
      </div>
      {showOwner ? (
        <p className="text-muted" data-testid="ic-party-view-owner">
          {nameOf(owner)} (owner): the project case above.</p>
      ) : (<>
      <p data-testid="ic-party-view-npv" data-established={row.npv !== null}
         className="text-muted">
        {row.npv === null ? partyReasonWords(row.reason) : `NPV: ${fmtLevel(row.npv)}`}
        {row.npv === null && fix === 'finance' && <>{' '}
          <InputsLink block="finance" label="Finance inputs ›" testId="ic-party-view-finance-link"
                      backTo="Investment" back={{ tab: 'investment', section: 'case' }} /></>}
        {row.npv === null && fix === 'parties' && <>{' '}
          <InputsLink block="parties" label="Edit in section 7 ›" testId="ic-party-view-parties-link"
                      backTo="Investment" back={{ tab: 'investment', section: 'case' }} /></>}
      </p>
      {lines.length === 0
        ? <p className="text-muted" data-testid="ic-party-view-empty">No money flows to or from {nameOf(row.participant)}.</p>
        : (
          <table className="w-full tabular-nums" data-testid="ic-party-view-lines">
            <thead><tr className="text-muted text-left">
              <th>Flow</th><th className="text-right">With the design</th>
              <th className="text-right">Counterfactual</th><th className="text-right">Change against the counterfactual</th>
            </tr></thead>
            <tbody>{lines.map(l => (
              <tr key={l.label} data-testid="ic-party-view-line">
                <td>{l.label}</td>
                <td className="text-right font-mono">{fmtLevel(l.withDesign)}</td>
                <td className="text-right font-mono">{fmtLevel(l.bau)}</td>
                <td className="text-right font-mono">{fmtChange(l.change)}</td>
              </tr>))}
            </tbody>
          </table>
        )}
      <p className="text-muted">Cash over the whole case, not discounted. A positive figure is cash the party receives.</p>
      {scenarios?.(row.participant, currency)}
      </>)}
    </section>
  )
}
