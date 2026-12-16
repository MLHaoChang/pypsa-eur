// Section 7, Commercial & parties (commercial-finance.md §2, slice K1): every
// commercial input in five blocks, 7a–7e. Guided and Expert mount the same
// editors (one editor per value, design §2.2): Guided shows each block's key
// parameters (§4) above its editors, Expert opens one block per tab.
//
// The split rule (§2.0): a field the optimisation reads (`lp_input`) stays
// shown whatever the Commercial group's state; commercial and finance proper
// (`commercial`) follows the group and gives way to "Outside scope. Add …".
// The class of each field is declared once, in the backend
// (`services/commercial/field_tags.py`), and read here from the generated
// `fieldTags.generated.json`: an editor collapses only when every field it
// writes is `commercial`. The finance editor holds the project currency, which
// the binding reads, so it stays; the parties designer collapses.
import { RevenueModelChoice } from './RevenueModelChoice'
import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { commercialApi, libraryApi, type DesignerContext } from '../../api/commercial'
import { financeApi } from '../../api/finance'
import { simulationApi } from '../../api/simulation'
import type { CommercialConfig, FinanceInputs, LibraryRef, TariffItem, ValueFlowConfig } from '../../api/types'
import FillFromPdf from '../../components/FillFromPdf'
import { ScopeGate } from '../../components/flowScope/ScopeGate'
import { librarySeriesLabel } from '../../plainNames'
import { unitPrice } from '../../utils/money'
import { useUIStore } from '../../store/uiStore'
import { displayName } from '../../utils/displayName'
import { nk } from '../../utils/queryKeys'
import RatesForm, { pct } from '../economics/RatesForm'
import { RATE_WORDS } from '../economics/rateWords'
import { idWords, useProjectCurrency } from '../results/commercialResults'
import { SiteConnectionSummary } from '../economics/SiteConnectionLink'
import SolveAssumptionsSummary from '../economics/SolveAssumptionsSummary'
import ContractsEditor from '../results/investment/ContractsEditor'
import { DISPATCH_WORDS, tenorWords, TYPE_WORDS } from '../results/investment/contractWords'
import FinanceInputsEditor from '../results/investment/FinanceInputsEditor'
import MarketPackCard from '../results/investment/MarketPackCard'
import TariffSection from '../results/investment/TariffSection'
import ParticipantsDesigner from './ParticipantsDesigner'
import { streamLabel } from './splitsModel'
import FIELD_TAGS from './fieldTags.generated.json'

export const COMMERCIAL_BLOCKS = [
  { id: 'prices', code: '7a', label: 'Prices & tariffs' },
  { id: 'contracts', code: '7b', label: 'Contracts & PPAs' },
  { id: 'markets', code: '7c', label: 'Markets & value streams' },
  { id: 'finance', code: '7d', label: 'Finance' },
  { id: 'parties', code: '7e', label: 'Parties' },
] as const
export type CommercialBlockId = typeof COMMERCIAL_BLOCKS[number]['id']

type TaggedModel = keyof typeof FIELD_TAGS
type FieldRef = readonly [TaggedModel, string]

/** The fields each editor writes, as the backend tags them
 *  (`fieldTags.generated.json`, from `services/commercial/field_tags.py`). */
export const EDITOR_FIELDS = {
  finance: Object.keys(FIELD_TAGS.FinanceInputs).map(f => ['FinanceInputs', f] as const),
  rates: [['SolverConfig', 'discount_rate']] as const,
  // The designer's party templates append contracts, whose home is 7b.
  parties: [['CommercialConfig', 'value_flows']] as const,
} satisfies Record<string, readonly FieldRef[]>

/** An editor follows the Commercial group only when every field it writes is
 *  `commercial`; one `lp_input` (or `by_item`) field keeps it shown (§2.0). */
export function followsGroup(fields: readonly FieldRef[]): boolean {
  return fields.every(([m, f]) => (FIELD_TAGS[m] as Record<string, { cls: string }>)[f]?.cls === 'commercial')
}

/** A part of a block that follows the Commercial group when its tags say so. */
function Collapsible({ block, fields, children }: {
  block: CommercialBlockId; fields: readonly FieldRef[]; children: ReactNode
}) {
  if (!followsGroup(fields)) return <>{children}</>
  return <ScopeGate card="commercial" testId={`commercial-${block}-scope`}>{children}</ScopeGate>
}

/** One block's editors, the same in Guided and Expert. */
export function CommercialBlockBody({ id }: { id: CommercialBlockId }) {
  // Each editor stays whole: the tags decide whether it follows the group.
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
      return <div className="flex flex-col gap-3"><RevenueModelChoice /><MarketsBody /></div>
    case 'finance':
      return (
        <div className="flex flex-col gap-3">
          <Collapsible block="finance" fields={EDITOR_FIELDS.rates}><RatesForm /></Collapsible>
          <SolveAssumptionsSummary />
          <Collapsible block="finance" fields={EDITOR_FIELDS.finance}><FinanceInputsEditor /></Collapsible>
        </div>
      )
    case 'parties':
      return <Collapsible block="parties" fields={EDITOR_FIELDS.parties}><ParticipantsDesigner /></Collapsible>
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

/** One summary line: at most three per block (UX), each the editor's own value
 *  in the editor's own unit; `hint` says what a rate is for. */
export type Row = { label: string; value: string; hint?: string }

const NOT_SET = 'Not set'
// Both rates in percent with RatesForm's own formatter, so they read alike side by side.
const percent = (v: number | null | undefined) => (v == null ? NOT_SET : `${pct(v)} %`)
/** A series by its title (the Library's `label`), else its name in words. */
const seriesWord = (r: LibraryRef | null | undefined, title?: string | null) =>
  (!r ? NOT_SET : title?.trim() ? title.trim() : librarySeriesLabel(r.id, r.version))

const UNIT: Record<TariffItem['unit'], string> = {
  per_kwh: '/kWh', per_kw_month: '/kW·month', per_kw_year: '/kW·year',
  per_month: '/month', per_kva_year: '/kVA·year', per_day: '/day',
}

function itemRates(items: TariffItem[], kinds: TariffItem['kind'][], currency: string): string | null {
  const chosen = items.filter(i => kinds.includes(i.kind) && i.direction !== 'revenue')
  const several = chosen.reduce((n, it) => n + it.periods.length, 0) > 1
  // When there are several parts, each says which it is: several items name the
  // item, several periods of one item name the period (an unnamed one, its item).
  const parts = chosen.flatMap(it => it.periods.map(p => {
    const period = it.periods.length > 1 ? p.name.trim() : ''
    const name = !several ? '' : [chosen.length > 1 || !period ? idWords(it.id) : '', period].filter(Boolean).join(' ')
    return `${name ? `${name} ` : ''}${unitPrice(p.rate, currency)}${UNIT[it.unit]}`
  }))
  return parts.length ? parts.join(' · ') : null
}

export function pricesRows(cfg: CommercialConfig | null | undefined, projectCurrency = 'EUR'): Row[] {
  const tariff = cfg?.import_tariff
  const items = tariff?.items ?? []
  // A tariff without its own currency is in the project's (the tariff editor says so).
  const cur = tariff?.currency || projectCurrency
  return [
    { label: 'Import tariff', value: tariff ? (tariff.name || tariff.id) : NOT_SET },
    { label: 'Energy rate', value: itemRates(items, ['energy'], cur) ?? 'None' },
    { label: 'Demand and capacity charges', value: itemRates(items, ['demand', 'capacity'], cur) ?? 'None' },
  ]
}

const CONTRACT_WORD: Record<string, string> = TYPE_WORDS

export function contractsRows(cfg: CommercialConfig | null | undefined, currency = 'EUR'): Row[] {
  const list = cfg?.contracts ?? []
  if (list.length === 0) return [{ label: 'Contracts', value: 'None' }]
  const rows = list.slice(0, list.length > 3 ? 2 : 3).map(c => {
    const bits: string[] = []
    if (c.type === 'ppa') {
      bits.push(`price ${unitPrice(c.price, currency)}/MWh`)
      if (c.changes_dispatch) bits.push(DISPATCH_WORDS.changes.toLowerCase())
    }
    if (c.type === 'cfd') bits.push(`strike ${unitPrice(c.strike, currency)}/MWh`)
    const tenor = 'tenor_years' in c ? tenorWords(c.tenor_years) : null
    if (tenor) bits.push(tenor)
    // An id that already names its type ("ppa_wind") is not prefixed twice ("PPA PPA wind").
    const type = CONTRACT_WORD[c.type] ?? c.type
    const name = idWords(c.id)
    const label = name.toLowerCase().startsWith(`${type.toLowerCase()} `) ? name : `${type} ${name}`
    return { label, value: bits.join(' · ') || 'Set' }
  })
  return list.length > 3 ? [...rows, { label: 'More contracts', value: String(list.length - 2) }] : rows
}

export function marketsRows(cfg: CommercialConfig | null | undefined,
                            titles: { import?: string | null; export?: string | null } = {}): Row[] {
  return [
    { label: 'Wholesale import price', value: seriesWord(cfg?.import_price_ref, titles.import) },
    { label: 'Export price', value: seriesWord(cfg?.export_price_ref, titles.export) },
  ]
}

export function financeRows(fin: FinanceInputs | null | undefined, lpRate: number | null | undefined): Row[] {
  return [
    { label: RATE_WORDS.lp, value: percent(lpRate),
      hint: 'Annualises each asset’s cost in the optimisation.' },
    { label: RATE_WORDS.wacc, value: percent(fin?.wacc_nominal),
      hint: 'Discounts the investment case’s cashflows.' },
    { label: 'Analysis years', value: fin?.analysis_years == null ? NOT_SET : String(fin.analysis_years) },
  ]
}

export function partiesRows(vf: ValueFlowConfig | null | undefined, siteParty: string | null | undefined,
                            items?: { tariff_items: DesignerContext['tariff_items'] }): Row[] {
  const owners = vf?.asset_owners ?? []
  const names = new Map((vf?.participants ?? []).map(p => [p.id, p.name || p.id]))
  const who = (id: string) => names.get(id) ?? id
  return [
    { label: 'Asset owners',
      value: owners.length === 0 ? NOT_SET : owners.map(o => `${displayName(o.asset_id)}: ${who(o.owner)}`).join(' · ') },
    { label: 'Export revenue goes to',
      value: !vf ? NOT_SET : vf.export_revenue_to === 'asset_owner' ? 'Each asset’s owner'
        : `The site party, ${siteParty ? who(siteParty) : NOT_SET}` },
    // K4: the party board's splits, one stream per entry.
    { label: 'Stream splits',
      value: (vf?.splits ?? []).length === 0 ? 'None'
        : (vf?.splits ?? []).map(sp => `${streamLabel(sp.stream, items)}: ${Object.entries(sp.shares)
          .map(([q, v]) => `${who(q)} ${Math.round(v * 1e4) / 100} %`).join(', ')}`).join(' · ') },
  ]
}

/** A Library series' title (its `label`); null while it loads or when it has none. */
function useSeriesTitle(ref: LibraryRef | null | undefined): string | null {
  const project = useUIStore(s => s.currentProject)
  const q = useQuery({ queryKey: nk(project, 'library', 'series', ref?.id ?? '', ref?.version ?? 0),
                       queryFn: () => libraryApi.getSeries(ref!.id, ref!.version),
                       enabled: !!ref, retry: false, staleTime: Infinity })
  const label = q.data?.meta?.label
  return typeof label === 'string' ? label : null
}

function KeyParameters({ id }: { id: CommercialBlockId }) {
  const project = useUIStore(s => s.currentProject)
  // The same queries (and keys) the block's editors read, so the summary and
  // the editor below it always show one value.
  const cfg = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                         queryFn: () => commercialApi.getCommercial(), enabled: id !== 'finance' })
  const fin = useQuery({ queryKey: nk(project, 'simulation', 'finance'), queryFn: () => financeApi.getFinance(),
                         enabled: id === 'finance' })
  const solver = useQuery({ queryKey: nk(project, 'solverConfig'), queryFn: simulationApi.getSolverConfig,
                            enabled: id === 'finance' })
  const vf = useQuery({ queryKey: nk(project, 'value_flows', 'state'), queryFn: () => commercialApi.getValueFlows(),
                        enabled: id === 'parties', retry: false })
  const designer = useQuery({ queryKey: nk(project, 'value_flows', 'designer'),
                              queryFn: () => commercialApi.getDesigner(), enabled: id === 'parties', retry: false })
  const currency = useProjectCurrency()
  const importTitle = useSeriesTitle(id === 'markets' ? cfg.data?.import_price_ref : null)
  const exportTitle = useSeriesTitle(id === 'markets' ? cfg.data?.export_price_ref : null)
  const rows = id === 'prices' ? pricesRows(cfg.data, currency)
    : id === 'contracts' ? contractsRows(cfg.data, currency)
      : id === 'markets' ? marketsRows(cfg.data, { import: importTitle, export: exportTitle })
        : id === 'finance' ? financeRows(fin.data?.finance, solver.data?.discount_rate)
          : partiesRows(vf.data?.value_flows, cfg.data?.site_party, designer.data)
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11px]" data-testid={`commercial-key-${id}`}>
      {rows.map(r => (
        <div key={r.label} className="contents">
          <dt className="text-muted">{r.label}</dt>
          <dd className="text-text">
            {r.value}
            {r.hint && <span className="block text-[10px] text-muted">{r.hint}</span>}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** Guided section 7: each block's key parameters, its editors under "More settings". */
export function CommercialShellGuided() {
  return (
    <div className="flex flex-col gap-3" data-testid="commercial-shell">
      {COMMERCIAL_BLOCKS.map(b => (
        <section key={b.id} className="space-y-2 rounded border border-border p-3" data-testid={`commercial-block-${b.id}`}
                 aria-labelledby={`commercial-block-${b.id}-h`}>
          <h3 id={`commercial-block-${b.id}-h`} className="text-h3 font-semibold text-text">{b.label}</h3>
          <KeyParameters id={b.id} />
          <details data-testid={`commercial-edit-${b.id}`}>
            <summary className="cursor-pointer text-[12px] text-muted hover:text-accent">More settings</summary>
            <div className="mt-3"><CommercialBlockBody id={b.id} /></div>
          </details>
        </section>
      ))}
    </div>
  )
}
