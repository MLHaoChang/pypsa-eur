// Section 7, Commercial & parties (commercial-finance.md §2, slice K1): every
// commercial input in five blocks, 7a–7e. Guided and Expert mount the same
// editors (one editor per value, design §2.2): Guided shows each block's key
// parameters (§4) above its editors, Expert opens one block per tab.
//
// The split rule (§2.0): a field the optimisation reads (`lp_input`) stays
// shown whatever the Commercial group's state; commercial and finance proper
// (`commercial`) follows the group and gives way to "Outside scope. Add …".
// The class of each field is declared once, in the backend
// (`services/commercial/field_tags.py`); this file only places the editors.
import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { commercialApi } from '../../api/commercial'
import { financeApi } from '../../api/finance'
import type { CommercialConfig, FinanceInputs, LibraryRef, TariffItem, ValueFlowConfig } from '../../api/types'
import FillFromPdf from '../../components/FillFromPdf'
import { ScopeGate } from '../../components/flowScope/ScopeGate'
import { librarySeriesLabel } from '../../plainNames'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import RatesForm from '../economics/RatesForm'
import { SiteConnectionSummary } from '../economics/SiteConnectionLink'
import SolveAssumptionsSummary from '../economics/SolveAssumptionsSummary'
import ContractsEditor from '../results/investment/ContractsEditor'
import FinanceInputsEditor from '../results/investment/FinanceInputsEditor'
import MarketPackCard from '../results/investment/MarketPackCard'
import TariffSection from '../results/investment/TariffSection'
import ParticipantsDesigner from './ParticipantsDesigner'

export const COMMERCIAL_BLOCKS = [
  { id: 'prices', code: '7a', label: 'Prices & tariffs' },
  { id: 'contracts', code: '7b', label: 'Contracts & PPAs' },
  { id: 'markets', code: '7c', label: 'Markets & value streams' },
  { id: 'finance', code: '7d', label: 'Finance' },
  { id: 'parties', code: '7e', label: 'Parties' },
] as const
export type CommercialBlockId = typeof COMMERCIAL_BLOCKS[number]['id']

/** A `commercial` part of a block: it follows the Commercial group (§2.0). */
function Collapsible({ block, children }: { block: CommercialBlockId; children: ReactNode }) {
  return <ScopeGate card="commercial" testId={`commercial-${block}-scope`}>{children}</ScopeGate>
}

/** One block's editors, the same in Guided and Expert. */
export function CommercialBlockBody({ id }: { id: CommercialBlockId }) {
  switch (id) {
    case 'prices':
      // Every editor here is read by the optimisation or holds an item it reads;
      // bill-only items sit in the same tariff and stay with it.
      return (
        <div className="flex flex-col gap-3">
          <SiteConnectionSummary />
          <FillFromPdf target="tariff" />
          <TariffSection />
        </div>
      )
    case 'contracts':
      // A dispatch-changing PPA is `lp_input`, so the list never collapses.
      return <div className="flex flex-col gap-3"><FillFromPdf target="ppa" /><ContractsEditor /></div>
    case 'markets':
      // The market pack writes prices and reserve products the LP reads.
      return <MarketsBody />
    case 'finance':
      return (
        <div className="flex flex-col gap-3">
          <RatesForm />
          <SolveAssumptionsSummary />
          <Collapsible block="finance"><FinanceInputsEditor /></Collapsible>
        </div>
      )
    case 'parties':
      return <Collapsible block="parties"><ParticipantsDesigner /></Collapsible>
  }
}

function MarketsBody() {
  const project = useUIStore(s => s.currentProject)
  const cfg = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                         queryFn: () => commercialApi.getCommercial() })
  if (!cfg.data) {
    return <p className="text-[11px] text-muted" data-testid="commercial-markets-empty">
      {cfg.isError ? 'The commercial set-up could not be read; reload before editing it.'
        : cfg.isPending ? 'Loading…' : 'Set the connection first: the market pack prices its point of connection.'}</p>
  }
  return <MarketPackCard cfg={cfg.data} />
}

// ---- Guided: the key parameters of each block (§4) -------------------------

type Row = { label: string; value: string }

const num = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 4 })
const pct = (v: number | null | undefined) => (v == null ? 'not set' : `${num(v * 100)} %`)
const seriesWord = (r: LibraryRef | null | undefined) => (r ? librarySeriesLabel(r.id, r.version) : 'not set')

const UNIT: Record<TariffItem['unit'], string> = {
  per_kwh: '/kWh', per_kw_month: '/kW·month', per_kw_year: '/kW·year',
  per_month: '/month', per_kva_year: '/kVA·year', per_day: '/day',
}

function itemRates(items: TariffItem[], kind: TariffItem['kind'], currency: string): string | null {
  const it = items.find(i => i.kind === kind && i.direction !== 'revenue')
  if (!it) return null
  return it.periods.map(p => `${it.periods.length > 1 ? `${p.name} ` : ''}${num(p.rate)} ${currency}${UNIT[it.unit]}`)
    .join(' · ')
}

export function pricesRows(cfg: CommercialConfig | null | undefined): Row[] {
  const tariff = cfg?.import_tariff
  const items = tariff?.items ?? []
  const cur = tariff?.currency ?? ''
  return [
    { label: 'Import tariff', value: tariff ? (tariff.name || tariff.id) : 'not set' },
    { label: 'Energy rate', value: itemRates(items, 'energy', cur) ?? 'none' },
    { label: 'Demand charge', value: itemRates(items, 'demand', cur) ?? 'none' },
    { label: 'Capacity charge', value: itemRates(items, 'capacity', cur) ?? 'none' },
    { label: 'Export price', value: seriesWord(cfg?.export_price_ref) },
  ]
}

const CONTRACT_WORD: Record<string, string> = {
  ppa: 'PPA', cfd: 'CfD', dr: 'Demand response', lease: 'Lease', eaas: 'Energy as a service', retail: 'Retail',
}

export function contractsRows(cfg: CommercialConfig | null | undefined): Row[] {
  const list = cfg?.contracts ?? []
  if (list.length === 0) return [{ label: 'Contracts', value: 'none' }]
  return list.map(c => {
    const bits: string[] = []
    if (c.type === 'ppa') {
      bits.push(`price ${num(c.price)}`)
      if (c.changes_dispatch) bits.push('changes dispatch')
    }
    if (c.type === 'cfd') bits.push(`strike ${num(c.strike)}`)
    if ('tenor_years' in c && typeof c.tenor_years === 'number') bits.push(`${c.tenor_years} years`)
    return { label: `${CONTRACT_WORD[c.type] ?? c.type} ${c.id}`, value: bits.join(' · ') || 'set' }
  })
}

export function marketsRows(cfg: CommercialConfig | null | undefined): Row[] {
  return [
    { label: 'Wholesale import price', value: seriesWord(cfg?.import_price_ref) },
    { label: 'Export price', value: seriesWord(cfg?.export_price_ref) },
  ]
}

export function financeRows(fin: FinanceInputs | null | undefined): Row[] {
  const gearing = (fin?.debt ?? []).reduce((s, d) => s + (d.gearing ?? 0), 0)
  return [
    { label: 'WACC for the investment case', value: pct(fin?.wacc_nominal) },
    { label: 'Inflation', value: pct(fin?.inflation) },
    { label: 'Analysis years', value: fin?.analysis_years == null ? 'not set' : String(fin.analysis_years) },
    { label: 'Debt share', value: (fin?.debt ?? []).length === 0 ? 'no debt' : pct(gearing) },
  ]
}

export function partiesRows(vf: ValueFlowConfig | null | undefined): Row[] {
  const owners = vf?.asset_owners ?? []
  const names = new Map((vf?.participants ?? []).map(p => [p.id, p.name || p.id]))
  return [
    ...(owners.length === 0 ? [{ label: 'Asset owners', value: 'not set' }]
      : owners.map(o => ({ label: `Owner of ${o.asset_id}`, value: names.get(o.owner) ?? o.owner }))),
    { label: 'Export revenue goes to',
      value: !vf ? 'not set' : vf.export_revenue_to === 'asset_owner' ? 'the asset owner' : 'the site' },
  ]
}

function KeyParameters({ id }: { id: CommercialBlockId }) {
  const project = useUIStore(s => s.currentProject)
  // The same queries (and keys) the block's editors read, so the summary and
  // the editor below it always show one value.
  const cfg = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                         queryFn: () => commercialApi.getCommercial(),
                         enabled: id === 'prices' || id === 'contracts' || id === 'markets' })
  const fin = useQuery({ queryKey: nk(project, 'simulation', 'finance'), queryFn: () => financeApi.getFinance(),
                         enabled: id === 'finance' })
  const vf = useQuery({ queryKey: nk(project, 'value_flows', 'state'), queryFn: () => commercialApi.getValueFlows(),
                        enabled: id === 'parties', retry: false })
  const rows = id === 'prices' ? pricesRows(cfg.data)
    : id === 'contracts' ? contractsRows(cfg.data)
      : id === 'markets' ? marketsRows(cfg.data)
        : id === 'finance' ? financeRows(fin.data?.finance)
          : partiesRows(vf.data?.value_flows)
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11px]" data-testid={`commercial-key-${id}`}>
      {rows.map(r => (
        <div key={r.label} className="contents">
          <dt className="text-muted">{r.label}</dt>
          <dd className="text-text">{r.value}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Guided section 7: each block's key parameters, its editors one click below. */
export function CommercialShellGuided() {
  return (
    <div className="flex flex-col gap-3" data-testid="commercial-shell">
      {COMMERCIAL_BLOCKS.map(b => (
        <section key={b.id} className="space-y-2 rounded border border-border p-3" data-testid={`commercial-block-${b.id}`}
                 aria-labelledby={`commercial-block-${b.id}-h`}>
          <h3 id={`commercial-block-${b.id}-h`} className="text-h3 font-semibold text-text">
            <span className="text-muted">{b.code}</span> {b.label}
          </h3>
          <KeyParameters id={b.id} />
          <details data-testid={`commercial-edit-${b.id}`}>
            <summary className="cursor-pointer text-[12px] text-muted hover:text-accent">Edit {b.label.toLowerCase()}</summary>
            <div className="mt-3"><CommercialBlockBody id={b.id} /></div>
          </details>
        </section>
      ))}
    </div>
  )
}
