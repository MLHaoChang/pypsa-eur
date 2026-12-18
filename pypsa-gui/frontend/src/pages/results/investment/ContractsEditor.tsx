// Results → Investment → Contracts (IC P3 WP3.7c): typed forms per P2 contract
// type (generated from `CONTRACT_FIELDS`; party pickers offer the participants,
// externals and contract parties) and the connection agreement (kind, caps,
// envelope series, curtailment, the capacity-fee item through the tariff
// builder's item editor, available_from, group). Library pins are shown. The
// server judges every combination: its 422 is shown at the contract it names.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { NumInput } from './NumInput'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { commercialApi, libraryApi, StaleEditError } from '../../../api/commercial'
import type { CommercialConfig, CommercialContract, ConnectionAgreement, LibraryRef, UpdateEntry } from '../../../api/types'
import { useUIStore } from '../../../store/uiStore'
import { openSectionInGuided, withReturnFrom, withReturnFromEconomics } from '../../../layout/flowNavigation'
import { networkApi } from '../../../api/network'
import { money, signedMoney } from '../../../utils/money'
import { useProjectCurrency } from '../commercialResults'
import { boundsHint } from '../../hubDesign/cards/LoadSettingsForm'
import { MissingLink, NamesPicker, PartySelect, TariffSelect, type Option, type Source } from './ContractPickers'
import { dispatchRefusals, sameParty, type DispatchRefusal } from './ppaDispatch'
import {
  currencyLabel, DISPATCH_REASON_WORDS, DISPATCH_WORDS, optionWord, tenorWords, TYPE_WORDS, UNKNOWN_TYPE,
} from './contractWords'
import { nk } from '../../../utils/queryKeys'
import { ItemEditor } from './TariffBuilder'
import { blankItem } from './tariffModel'
import { SeriesSelect } from './SeriesSelect'
import {
  blankContract, CONNECTION, CONNECTION_LABELS, CONTRACT_ASSET_CLASSES, CONTRACT_FIELDS, OPEN_CONTRACT, CONTRACT_TYPES, contractErrors, contractType,
  isPlaceholder, onOpenContractRequest, missingRequired, needOwnValues, nextContractId, setField, startingPoint, unchangedPrices,
  unfilledPlaceholders, type ContractType, type FieldSpec,
} from './contractModel'
import { ACTION } from './actionStyle'
import LibraryUpdateNotice from './LibraryUpdateNotice'
import { buildUpdate } from './libraryUpdates'
import { SaveToLibrary } from './SaveToLibrary'

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'

function Errors({ list }: { list: string[] }) {
  if (!list.length) return null
  return <ul role="alert" className="text-[11px] text-danger pl-3 list-disc">
    {list.map(e => <li key={e}>{e}</li>)}</ul>
}

/** A neutral chip: a state the user can read, not a problem (UX 27 on S2b). */
const CHIP = 'border border-border rounded px-1 text-muted text-[10px]'
const WARN_CHIP = 'border border-warn rounded px-1 text-warn text-[10px]'

// ── the list row and the one jump out of 7b (SCU04 K7a) ─────────────────────

type MissingWhat = 'asset' | 'load' | 'party' | 'tariff'
const MISSING_WORDS: Record<MissingWhat, string> = {
  asset: 'asset', load: 'load', party: 'party', tariff: 'import tariff',
}
/** Section 5's or 4's list, where an asset or a load is added: the Guided card, or the
 *  Expert table. Back returns to 7b, on its tab, with the contract still open. */
function openList(section: 'assets' | 'loads', table: string, expert: boolean) {
  withReturnFromEconomics(() => {
    const ui = useUIStore.getState()
    if (expert) { ui.setActiveSection(section); ui.setSlidePanel(null); ui.requestBottomTab(table) }
    else openSectionInGuided(section)
  }, BACK_LABEL, 'contracts')
}
const BACK_LABEL = 'Contracts & PPAs'
/** Section 7's own blocks: the Expert tab, or the Guided block opened and scrolled to. */
function openCommercialBlock(block: 'parties' | 'prices', expert: boolean) {
  // Expert: another tab, away from the open contract, so Back returns to it (UX 52 ask 2).
  if (expert) { withReturnFromEconomics(() => useUIStore.getState().requestEconomicsTab(block), BACK_LABEL, 'contracts'); return }
  const edit = document.querySelector<HTMLDetailsElement>(`[data-testid="commercial-edit-${block}"]`)
  if (edit) edit.open = true
  document.querySelector<HTMLElement>(`[data-testid="commercial-block-${block}"]`)?.scrollIntoView?.({ block: 'start' })
}
const MISSING_TARGETS: Record<MissingWhat, (expert: boolean) => void> = {
  asset: x => openList('assets', 'Generators', x),
  load: x => openList('loads', 'Loads', x),
  party: x => openCommercialBlock('parties', x),
  tariff: x => openCommercialBlock('prices', x),
}

const PARTY_KEYS: Record<ContractType, string[]> = {
  ppa: ['seller', 'buyer'], cfd: ['generator_owner', 'counterparty'], dr: ['counterparty'],
  lease: ['lessor', 'lessee'], eaas: ['provider', 'customer'], retail: ['retailer', 'customer'],
}
const filled = (v: unknown): v is string => typeof v === 'string' && !!v.trim() && !isPlaceholder(v)

const rowName = (c: CommercialContract, type: ContractType | null) =>
  `${type ? TYPE_WORDS[type] : 'contract'} ${c.id ?? ''}`

/** The row's money, through the shared helper: the price that defines the contract. */
function rowPrice(c: Record<string, unknown>, type: ContractType, currency: string): string | null {
  const num = (k: string) => (typeof c[k] === 'number' && Number.isFinite(c[k]) ? c[k] as number : null)
  const per = (k: string, unit: string) => { const v = num(k); return v === null ? null : `${money(v, currency)} ${unit}` }
  switch (type) {
    case 'ppa': return c.pricing === 'market_plus_premium'
      ? (num('premium_eur_per_mwh') === null ? null : `market ${signedMoney(num('premium_eur_per_mwh')!, currency)} per MWh`)
      : per('price', 'per MWh')
    case 'cfd': return per('strike', 'per MWh strike')
    case 'dr': return per('availability_eur_per_mw_year', 'per MW-year')
    case 'lease': { const v = num('annual_payment'); return v === null ? null : `${money(v, currency)} a year` }
    case 'eaas': return per('fee_eur_per_mwh', 'per MWh') ?? (num('fee_eur_per_year') === null ? null
      : `${money(num('fee_eur_per_year')!, currency)} a year`)
    default: return null
  }
}

/** "PPA · ppa_1 · Solar BV, Site · pv, wind · € 80 per MWh · 15 years" (UX condition 3). */
function rowSummary(c: Record<string, unknown>, type: ContractType | null,
                    party: (v: string) => string, currency: string): string {
  if (!type) return `${UNKNOWN_TYPE} · ${String(c.id ?? '')}`
  const names = (k: string) => (Array.isArray(c[k]) ? (c[k] as unknown[]).filter(filled) : [])
  const picked = type === 'dr' ? names('load_ids') : names('asset_ids')
  const parts = [
    TYPE_WORDS[type], String(c.id ?? ''),
    PARTY_KEYS[type].map(k => c[k]).filter(filled).map(party).join(', '),
    picked.length > 3 ? `${picked.slice(0, 3).join(', ')} and ${picked.length - 3} more` : picked.join(', '),
    rowPrice(c, type, currency), tenorWords(c.tenor_years),
  ]
  return parts.filter(Boolean).join(' · ')
}

/** What a field's pickers read, shared by every contract's editor. */
interface FieldCtx {
  parties: Source<Option>; assets: Source<Option & { component: string }>; loads: Source<Option>
  series: LibraryRef[]; tariff: { id: string; name: string } | null; currency: string
  missing: (what: MissingWhat) => ReactNode
}

function Field({ spec, contract, type, label, ctx, set, illustrative = false }: {
  spec: FieldSpec; contract: Record<string, unknown>; type: ContractType; label: string; ctx: FieldCtx
  set: (value: unknown) => void
  /** The value is still an illustrative Library default (SCU06 S2b, GK condition 4). */
  illustrative?: boolean
}) {
  const v = contract[spec.key]
  const shown = currencyLabel(spec.label, ctx.currency)
  const name = `${label} ${shown}`
  // An integer field sends what was typed: 2.5 is the server's to refuse,
  // never truncated to 2 (WP3.7c review #6).
  let control
  switch (spec.kind) {
    case 'number': case 'int': {
      // NumInput keeps the typed text ("0.0" stays while typing 0.05 — WP4.7
      // review B1, the same controlled-number reset).
      const hint = spec.bounds ? boundsHint(spec.bounds) : ''
      control = <>
        <NumInput step={spec.kind === 'int' ? 1 : 'any'} aria-label={name}
                  className={`${input} w-28`} value={v} onChange={set} />
        {hint && <span className="text-muted">{hint}</span>}</>
      break
    }
    case 'select':
      control = <select aria-label={name} className={input} value={String(v ?? '')}
                        onChange={e => set(e.target.value || null)}>
        {!spec.required && <option value="">(default)</option>}
        {spec.options!.map(o => <option key={o} value={o}>{optionWord(spec.key, o)}</option>)}
      </select>
      break
    case 'bool':
      control = <input type="checkbox" aria-label={name}
                       checked={v == null ? Boolean(spec.defaultTrue) : Boolean(v)}
                       onChange={e => set(e.target.checked || (spec.defaultTrue ? false : null))} />
      break
    case 'assets': {
      const classes = CONTRACT_ASSET_CLASSES[type]
      const list = ctx.assets.list && (classes ? ctx.assets.list.filter(a => classes.includes(a.component))
                                               : ctx.assets.list)
      control = <NamesPicker label={name} what="assets" word="assets" value={(v as string[] | undefined) ?? []}
                             source={{ ...ctx.assets, list }} onChange={set} missing={ctx.missing('asset')}
                             inNetwork={new Set((ctx.assets.list ?? []).map(o => o.value))} />
      break
    }
    case 'loads':
      control = <NamesPicker label={name} what="loads" word="loads" value={(v as string[] | undefined) ?? []}
                             source={ctx.loads} onChange={set} missing={ctx.missing('load')} />
      break
    case 'party':
      control = <PartySelect label={name} value={v} required={!!spec.required} source={ctx.parties}
                             onChange={set} missing={ctx.missing('party')} />
      break
    case 'tariff':
      control = <TariffSelect label={name} value={v} tariff={ctx.tariff} onChange={set}
                              missing={ctx.missing('tariff')} />
      break
    case 'series':
      control = <SeriesSelect label={name} value={(v as LibraryRef | null | undefined) ?? null}
                              series={ctx.series} onChange={set} />
      break
    default:
      control = <input aria-label={name} className={`${input} w-40`}
                       value={isPlaceholder(v) ? '' : String(v ?? '')}
                       onChange={e => set(e.target.value)} />
  }
  const multi = spec.kind === 'assets' || spec.kind === 'loads'
  return (
    <div className="flex gap-2 items-start">
      <span className={`w-48 shrink-0 ${multi ? '' : 'pt-0.5'}`}>{shown}{spec.required || spec.kind === 'bool' ? '' : ' (optional)'}</span>
      <span className="flex flex-col gap-0.5">
        <span className="flex flex-wrap items-center gap-2">{control}</span>
        {spec.note && <span className="text-warn" data-testid="ce-field-note">{spec.note}</span>}</span>
      {(isPlaceholder(v) || (Array.isArray(v) && v.some(isPlaceholder))) && (
        <span className="text-muted" data-testid="ce-fill-in">Fill in your own</span>)}
      {illustrative && <span className={CHIP} data-testid="ce-illustrative">Illustrative EU default</span>}
    </div>
  )
}

function ConnectionEditor({ current, series, errors, notice, onSave }: {
  current: ConnectionAgreement | null | undefined; series: LibraryRef[]; errors: string[]
  notice?: (dirty: boolean) => ReactNode
  onSave: (c: ConnectionAgreement | null) => Promise<boolean>
}) {
  const [c, setC] = useState<ConnectionAgreement | null>(current ?? null)
  const set = (patch: Partial<ConnectionAgreement>) => setC(prev => ({ ...(prev as ConnectionAgreement), ...patch }))
  const num = (t: string) => (t === '' ? null : Number(t))
  // No cap until one is typed: a firm 0 MW import cap is never a default
  // (the server refuses a missing cap; WP3.7c review #11).
  const noCap = null as unknown as number
  if (!c) {
    return (
      <div className="space-y-1">
        <p className="text-muted">No connection agreement: the import link is uncapped by a contract.</p>
        <button type="button" className={ACTION} onClick={() => setC({ kind: 'firm', import_cap_mw: noCap,
          available_from: `${new Date().getFullYear()}-01-01` })}>Add a connection agreement</button>
      </div>
    )
  }
  return (
    <fieldset className="border border-border rounded p-2 space-y-1" data-testid="ce-connection">
      <legend className="font-semibold">Connection agreement</legend>
      {c.library_ref && <p className="text-muted" data-testid="ce-connection-pin">
        Copied from Library item {c.library_ref.id} v{c.library_ref.version}.</p>}
      {notice?.(JSON.stringify(c) !== JSON.stringify(current ?? null))}
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.kind}</span>
        <select aria-label="Connection kind" className={input} value={c.kind}
                onChange={e => set({ kind: e.target.value as ConnectionAgreement['kind'] })}>
          <option value="firm">firm</option><option value="non_firm_static">non-firm, static</option>
          <option value="non_firm_dynamic">non-firm, dynamic (envelope)</option>
          <option value="fca">flexible connection (FCA)</option></select></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.import_cap_mw}</span>
        <input type="number" step="any" min={0} aria-label="Import cap (MW)" className={`${input} w-28`}
               value={c.import_cap_mw ?? ''}
               onChange={e => set({ import_cap_mw: e.target.value === '' ? noCap : Number(e.target.value) })} /></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.export_cap_mw}</span>
        <input type="number" step="any" min={0} aria-label="Export cap (MW)" className={`${input} w-28`}
               value={c.export_cap_mw ?? ''} onChange={e => set({ export_cap_mw: num(e.target.value) })} /></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.envelope}</span>
        <SeriesSelect label="Envelope series" value={c.envelope ?? null} series={series}
                      onChange={r => set({ envelope: r })} /></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.curtailment_hours_per_year}</span>
        <input type="number" step="any" min={0} aria-label="Curtailment hours a year" className={`${input} w-28`}
               value={c.curtailment_hours_per_year ?? ''}
               onChange={e => set({ curtailment_hours_per_year: num(e.target.value) })} /></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.curtailment_compensation_eur_per_mwh}</span>
        <input type="number" step="any" min={0} aria-label="Curtailment compensation per MWh" className={`${input} w-28`}
               value={c.curtailment_compensation_eur_per_mwh ?? ''}
               onChange={e => set({ curtailment_compensation_eur_per_mwh: num(e.target.value) })} /></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.available_from}</span>
        <input type="date" aria-label="Available from" className={input} value={c.available_from}
               onChange={e => set({ available_from: e.target.value })} /></label>
      <label className="flex items-center gap-2"><span className="w-48">{CONNECTION_LABELS.group}</span>
        <input aria-label="Connection group" className={input} value={c.group ?? ''}
               onChange={e => set({ group: e.target.value || null })} /></label>
      {c.capacity_fee ? (
        <>
          <p className="text-muted">The capacity fee is a capacity item, per kW-year or kW-month, with a single all-year period (no windows or tiers).</p>
          <ItemEditor item={c.capacity_fee} idx={0} set={it => set({ capacity_fee: it })}
                      kinds={['capacity']} units={['per_kw_year', 'per_kw_month']}
                      remove={() => set({ capacity_fee: null })} errors={[]} />
        </>
      ) : (
        <button type="button" className={ACTION}
                onClick={() => set({ capacity_fee: { ...blankItem('capacity', 'capacity_fee') } })}>
          Add a capacity fee</button>
      )}
      <Errors list={errors} />
      <div className="flex gap-2">
        <button type="button" className="px-2 py-1 rounded bg-accent text-on-accent"
                onClick={() => { void onSave(c) }}>Save the connection agreement</button>
        {/* Removed only once the server has removed it (WP3.7c review #4). */}
        <button type="button" className={ACTION}
                onClick={async () => { if (await onSave(null)) setC(null) }}>
          Remove the connection agreement</button>
      </div>
      <SaveToLibrary kind="connection_agreement" what="the connection agreement"
                     item={c as unknown as Record<string, unknown>} suggest="" />
    </fieldset>
  )
}

/** The form's copy: an untagged P0-era contract gets the type its fields give
 *  (as the server tags it on save), so clearing a field never turns it into
 *  another type mid-edit (WP3.7c round 2). */
const tagged = (list: CommercialContract[]) => structuredClone(list).map(c => (
  (c as { type?: unknown }).type == null ? { ...c, type: contractType(c) } as CommercialContract : c))

/** Where a contract was copied from, with a way back to that item (UX 27 on S2b). */
function LibrarySource({ ref_ }: { ref_: NonNullable<CommercialContract['library_ref']> }) {
  const open = () => withReturnFrom(() => {
    const ui = useUIStore.getState()
    ui.focusLibraryItem({ kind: ref_.kind, id: ref_.id, version: ref_.version })
    ui.setSlidePanel('library')
  })
  return (
    <p className="text-muted">Copied from Library item “{ref_.id}” v{ref_.version}{' '}
      <button type="button" className={ACTION} aria-label={`Open “${ref_.id}” v${ref_.version} in the Commercial library`}
              onClick={open}>›</button></p>
  )
}

export default function ContractsEditor() {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const mode = useUIStore(s => s.uiMode)
  const currency = useProjectCurrency()
  const commercial = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                                queryFn: () => commercialApi.getCommercial() })
  const flows = useQuery({ queryKey: nk(project, 'value_flows', 'state'),
                           queryFn: () => commercialApi.getValueFlows(), retry: false })
  const series = useQuery({ queryKey: nk(project, 'library', 'series'),
                            queryFn: () => libraryApi.listSeries(), retry: false })
  // The pickers' lists: section 5's assets (with the LP's on-site generators), section 4's loads.
  const designer = useQuery({ queryKey: nk(project, 'value_flows', 'designer'),
                              queryFn: () => commercialApi.getDesigner(), retry: false,
                              enabled: !!commercial.data })
  const loads = useQuery({ queryKey: nk(project, 'loads'), queryFn: networkApi.getLoads, retry: false })
  // SCU 05 L3: the pinned items with a later Library version (read-only; a failed read shows none).
  const updates = useQuery({ queryKey: nk(project, 'commercial', 'library_updates'),
                             queryFn: () => commercialApi.getLibraryUpdates(), retry: false })
  const [contracts, setContracts] = useState<CommercialContract[] | null>(null)
  // The stored list the edits started from: a save over a list changed since
  // (the assistant, a template's drafts) is refused, never overwritten (review #10).
  const [baseline, setBaseline] = useState<string | null>(null)
  const [errors, setErrors] = useState<Map<number, string[]>>(new Map())
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const [newType, setNewType] = useState<ContractType>('ppa')
  // The Library fill-ins left at the last save: one line beside the save button (UX 27 on S2b).
  const [fillRefusal, setFillRefusal] = useState<string | null>(null)
  const [scrollTo, setScrollTo] = useState<string | null>(null)
  // One editor open at a time, by position (UX condition 6); a removed contract can be put back.
  const [open, setOpen] = useState<number | null>(null)
  // A contract reopened on Back: shown, its Guided "More settings" opened, and scrolled to.
  const [reveal, setReveal] = useState<number | null>(null)
  useEffect(() => {
    if (reveal === null) return
    setReveal(null)
    const el = document.querySelector<HTMLElement>(`[data-testid="ce-contract-${reveal}"]`)
    const details = el?.closest('details')
    if (details) details.open = true
    el?.scrollIntoView?.({ block: 'center' })
  }, [reveal])
  const [removed, setRemoved] = useState<{ at: number; contract: CommercialContract } | null>(null)
  // The drafts belong to one project: a switch starts again from its stored list (GK B (99) ruling 3).
  const [draftProject, setDraftProject] = useState(project)
  if (draftProject !== project) {
    setDraftProject(project); setContracts(null); setBaseline(null); setOpen(null); setRemoved(null)
    setErrors(new Map()); setMessage(null); setFillRefusal(null)
  }
  // The ids the stored list holds: any other contract in the form is not saved yet.
  const savedIds = useMemo(() => {
    try { return new Set((JSON.parse(baseline ?? '[]') as Array<{ id?: string }>).map(c => c.id)) }
    catch { return new Set<string | undefined>() }
  }, [baseline])

  useEffect(() => {
    if (commercial.data !== undefined && contracts === null && !commercial.isFetching) {
      const list = tagged(commercial.data?.contracts ?? [])
      setContracts(list)
      setBaseline(JSON.stringify(commercial.data?.contracts ?? []))
      const was = list.findIndex(c => c.id === OPEN_CONTRACT.get(project ?? ''))
      setOpen(was >= 0 ? was : null)
      if (was >= 0) setReveal(was)
    }
  }, [commercial.data, commercial.isFetching, contracts, project])
  // A card on the party board asks for one contract (SCU04 K7b): open it, as a Back return does.
  useEffect(() => onOpenContractRequest((p, id) => {
    if (p !== (project ?? '') || !contracts) return
    const at = contracts.findIndex(c => c.id === id)
    if (at >= 0) { setOpen(at); setReveal(at) }
  }), [contracts, project])
  useEffect(() => {
    if (!contracts) return
    const id = open !== null ? contracts[open]?.id : undefined
    if (id) OPEN_CONTRACT.set(project ?? '', id); else OPEN_CONTRACT.delete(project ?? '')
  }, [open, contracts, project])
  // A new stored revision (the assistant, a template) replaces an unedited form;
  // an edited one keeps its edits and the save is refused as changed (review #10).
  const stored = commercial.data === undefined || commercial.isFetching ? null
    : JSON.stringify(commercial.data?.contracts ?? [])
  const dirty = contracts !== null && baseline !== null
    && JSON.stringify(contracts) !== JSON.stringify(tagged(JSON.parse(baseline) as CommercialContract[]))
  useEffect(() => {
    if (stored === null || baseline === null || stored === baseline || dirty) return
    setContracts(tagged(JSON.parse(stored) as CommercialContract[])); setBaseline(stored)
    setOpen(null); setRemoved(null)
  }, [stored, baseline, dirty])
  // "Use as a starting point" in the Library: an unsaved copy at the end of
  // the list, saved only by "Save the contracts" (SCU06 S2b).
  const start = useUIStore(s => s.contractStart)
  useEffect(() => {
    if (!start || !contracts || !commercial.data) return
    // One editor takes it, where two are mounted (section 7 and Economics).
    if (useUIStore.getState().contractStart !== start) return
    useUIStore.getState().clearContractStart()
    const item = `Library item “${start.ref.id}” v${start.ref.version}`
    // One unsaved copy per item version: a second click points to the first.
    const unsaved = contracts.find(c => c.library_ref?.id === start.ref.id
      && c.library_ref?.version === start.ref.version && !savedIds.has(c.id))
    if (unsaved) {
      setScrollTo(unsaved.id); setOpen(contracts.indexOf(unsaved))
      setMessage({ tone: 'ok', text: `An unsaved copy of ${item} is already in the list: ${unsaved.id}.` })
      return
    }
    const added = startingPoint(start.payload, start.ref, contracts)
    setContracts([...contracts, added]); setErrors(new Map()); setScrollTo(added.id)
    setOpen(contracts.length)                          // the copy's editor, to fill in its values
    const fill = unfilledPlaceholders(added)
    setMessage({ tone: 'ok', text: `Added ${added.id}, a copy of ${item}. `
      + (fill.length ? `${needOwnValues(fill)}, then save the contracts.` : 'Save the contracts to keep it.') })
  }, [start, contracts, commercial.data, savedIds])
  useEffect(() => {
    if (!scrollTo) return
    setScrollTo(null)
    Array.from(document.querySelectorAll<HTMLElement>('[data-contract-id]'))
      .find(el => el.dataset.contractId === scrollTo)?.scrollIntoView?.({ block: 'center' })
  }, [scrollTo])
  // The Library items the contracts were copied from: a price still equal to
  // an illustrative item's is labelled as one (SCU06 S2b, GK condition 4).
  const sourceRefs = (contracts ?? []).map(c => c.library_ref)
    .filter((r): r is NonNullable<typeof r> => !!r && r.kind === 'contract')
  const sources = useQueries({ queries: sourceRefs.map(r => ({
    queryKey: nk(project, 'library', 'item', 'contract', r.id, r.version),
    queryFn: () => libraryApi.getItem('contract', r.id, r.version), retry: false })) })
  const illustrativePrices = (c: CommercialContract): Set<string> => {
    const r = c.library_ref
    const item = r && sources[sourceRefs.findIndex(x => x.id === r.id && x.version === r.version)]?.data
    if (!item || item.meta?.source !== 'illustrative') return new Set()
    return new Set(unchangedPrices(c, item.payload as Record<string, unknown>))
  }

  if (commercial.isError) {
    return <p className="text-[11px] text-warn py-2">The project's contracts could not be read; reload before editing them.</p>
  }
  if (commercial.data === null) {
    return <p className="text-[11px] text-muted py-2">Set up the commercial config (the point of connection) before adding contracts.</p>
  }
  if (!contracts || !commercial.data) return <p className="text-[11px] text-muted py-2">Loading the contracts…</p>
  const cfg: CommercialConfig = commercial.data
  const site = cfg.site_party ?? 'site'
  const vf = flows.data?.status === 'ok' ? flows.data.value_flows : null
  const board = (vf?.participants ?? []).map(p => ({ value: p.id, label: p.name || p.id }))
  const partyList: Option[] | null = flows.isError || designer.isError ? null
    : !flows.data || !designer.data ? null
    : [...new Map<string, Option>([
        [site, { value: site, label: board.find(p => sameParty(p.value, site))?.label ?? site }],
        ...board.filter(p => !sameParty(p.value, site)).map(p => [p.value, p] as const),
        ...(vf?.externals ?? designer.data.default_externals).map(e => [e, { value: e, label: e }] as const),
      ]).values()]
  const partyLabel = (v: string) => partyList?.find(o => o.value === v)?.label ?? v
  const parties: Source<Option> = { list: partyList, error: flows.isError || designer.isError,
    retry: () => { void flows.refetch(); void designer.refetch() } }
  const assets: Source<Option & { component: string }> = {
    list: designer.data ? designer.data.assets.filter(a => a.component !== 'Line' && a.component !== 'Transformer')
      .map(a => ({ value: a.name, label: a.name, hint: a.carrier || undefined, component: a.component })) : null,
    error: designer.isError, retry: () => { void designer.refetch() } }
  const loadList: Source<Option> = {
    list: loads.data ? loads.data.map(l => ({ value: l.name, label: l.name })) : null,
    error: loads.isError, retry: () => { void loads.refetch() } }
  const dispatchAssets = (designer.data?.assets ?? []).map(a => ({ name: a.name, component: a.component,
                                                                  site_generator: a.site_generator }))
  // No verdict until the assets are read: a guess would flag a sound PPA (K7a review #1).
  const refusals = designer.data
    ? dispatchRefusals(contracts as unknown as Record<string, unknown>[], site, dispatchAssets)
    : new Map<number, DispatchRefusal | null>()
  const verdict = (i: number): Verdict => (designer.data ? refusals.get(i) ?? null
    : designer.isError ? 'unread' : 'checking')
  // The one jump out of 7b: to where the missing item can be added, Back returns here.
  const away = dirty ? 'Save or discard the changes first, then add it.' : undefined
  const missing = (what: MissingWhat): ReactNode => {
    const go = MISSING_TARGETS[what]
    return <MissingLink word={MISSING_WORDS[what]} blocked={away}
                        open={() => go(mode === 'expert')} />
  }
  const ctx: FieldCtx = { parties, assets, loads: loadList, series: series.data ?? [], currency, missing,
    tariff: cfg.import_tariff ? { id: cfg.import_tariff.id, name: cfg.import_tariff.name } : null }

  const save = async (patch: Partial<CommercialConfig>, what: string): Promise<boolean> => {
    setMessage(null); setErrors(new Map())
    try {
      await commercialApi.saveCommercial(patch as never)
      setMessage({ tone: 'ok', text: `${what} saved. The bill and the ledger follow on the next read; re-solve if a contract changes the dispatch.` })
      await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
      await qc.invalidateQueries({ queryKey: nk(project, 'results') })
      await qc.invalidateQueries({ queryKey: nk(project, 'value_flows') })
      return true
    } catch (e) {
      const r = (e as { response?: { status?: number; data?: { detail?: unknown } } })?.response
      setErrors(contractErrors(r?.data?.detail ?? (e instanceof Error ? e.message : null), contracts))
      setMessage({ tone: 'error', text: `${what} not saved: the server refused it (see below).` })
      return false
    }
  }
  // The one click: built from the STORED config and saved under its revision, so a pin that moved
  // since the list was read is stale (nothing written), never a partial update.
  const applyUpdate = async (entry: UpdateEntry): Promise<string | null> => {
    setMessage(null); setErrors(new Map())
    try {
      const done = await commercialApi.saveCommercialIf(stored => {
        const built = buildUpdate(stored, entry)
        return built.stale ? null : built.patch
      })
      await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
      if (done.stale) return 'This item changed since the list was read. The list is refreshed; nothing was updated.'
      await qc.invalidateQueries({ queryKey: nk(project, 'results') })
      await qc.invalidateQueries({ queryKey: nk(project, 'value_flows') })
      setMessage({ tone: 'ok', text: `Updated to version ${entry.latest.version}. Re-solve if a contract changes the dispatch.` })
      return null
    } catch (e) {
      // A refusal (the config changed under us, 412, or the server's 409/422) leaves the list as it
      // was read: refresh it so the next click starts from what is stored.
      await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
      return e instanceof StaleEditError
        ? 'The project changed since the list was read. The list is refreshed; nothing was updated.'
        : 'Not updated: the server refused it.'
    }
  }
  const updateOf = (slot: UpdateEntry['slot'], id?: string) =>
    updates.data?.find(u => u.slot === slot && (slot !== 'contract' || u.contract_id === id))
  const saveContracts = async () => {
    // A blank required party or id is refused here (the model takes '').
    const blank = new Map(contracts.map((c, i) => [i, missingRequired(c).map(m => currencyLabel(m, currency))] as const)
      .filter(([, m]) => m.length))
    // A Library template's fill-in left in place: refused here in the server's words.
    setFillRefusal(null)
    const left = contracts.map(c => [c.id, unfilledPlaceholders(c)] as const).filter(([, f]) => f.length)
    if (left.length) {
      setMessage(null); setErrors(new Map())
      setFillRefusal(`The contracts were not saved: ${left.map(([id, f]) => `in ${id}, ${needOwnValues(f)}`).join('; ')}.`)
      return
    }
    if (blank.size) {
      setErrors(blank)
      setMessage({ tone: 'error', text: 'The contracts were not saved: fill in the required fields (see below).' })
      return
    }
    try {
      const stored = await commercialApi.getCommercial()
      if (JSON.stringify(stored?.contracts ?? []) !== baseline) {
        setErrors(new Map())
        setMessage({ tone: 'error', text: 'The contracts were not saved: the project\'s contracts changed since they were loaded (the assistant or a template may have added some). Reload them, then redo the edits.' })
        return
      }
    } catch (e) {
      setMessage({ tone: 'error', text: `The contracts were not saved: the project could not be read (${e instanceof Error ? e.message : 'error'}).` })
      return
    }
    // After a save the stored form (the server may tag or normalise) is the
    // new baseline; the form keeps its state (the connection editor's included).
    if (await save({ contracts }, 'The contracts')) {
      // The stored form replaces the draft, so the form shows only what the project holds.
      try { const fresh = (await commercialApi.getCommercial())?.contracts ?? []
            setContracts(tagged(fresh)); setBaseline(JSON.stringify(fresh)) }
      catch { setBaseline(null) }                      // unknown: the next save asks for a reload
    }
  }
  const reload = async () => {
    setMessage(null); setErrors(new Map())
    try {
      const fresh = (await commercialApi.getCommercial())?.contracts ?? []
      setContracts(tagged(fresh)); setBaseline(JSON.stringify(fresh))
      await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
    } catch (e) {
      setMessage({ tone: 'error', text: `The contracts could not be reloaded (${e instanceof Error ? e.message : 'error'}).` })
    }
  }
  const edit = (next: CommercialContract[], clearErrors = false) => {
    setContracts(next)
    setFillRefusal(null)                               // the refusal named the list as it was
    // Errors are by position: an added or removed contract moves them (review #7).
    if (clearErrors) setErrors(new Map())
  }

  const discard = () => {
    if (baseline === null) return
    setContracts(tagged(JSON.parse(baseline) as CommercialContract[]))
    setErrors(new Map()); setFillRefusal(null); setRemoved(null); setMessage(null)
    setOpen(o => (o !== null && o < (JSON.parse(baseline) as unknown[]).length ? o : null))
  }
  const remove = (i: number) => {
    setRemoved({ at: i, contract: contracts[i] })
    edit(contracts.filter((_, j) => j !== i), true)
    setOpen(null)
  }
  const undoRemove = () => {
    if (!removed) return
    const next = [...contracts]; next.splice(removed.at, 0, removed.contract)
    edit(next, true); setOpen(removed.at); setRemoved(null)
  }

  return (
    <div className="space-y-4 text-[11px]" data-testid="contracts-editor">
      {message && <p role="status" className={message.tone === 'ok' ? 'text-success' : 'text-danger'}>
        {message.text}</p>}
      <Errors list={errors.get(-1) ?? []} />
      {contracts.length > 0 && (
        <p className="text-muted" data-testid="ce-dispatch-key">
          <span className={CHIP}>{DISPATCH_WORDS.changes}</span>{' '}
          <span className={CHIP}>{DISPATCH_WORDS.settles}</span>{' '}
          <span className={WARN_CHIP}>{DISPATCH_WORDS.refusedChip}</span>{' '}{DISPATCH_WORDS.key}</p>)}
      <ul className="flex flex-col gap-1" aria-label="Contracts" data-testid="ce-list">
        {contracts.map((c, i) => {
          const rec = c as unknown as Record<string, unknown>
          const type = contractType(c)
          const isOpen = open === i
          const left = missingRequired(c).map(m => currencyLabel(m.replace(/: required$/, ''), currency))
          const edited = baseline !== null && !savedIds.has(c.id)
          return (
            <li key={i} className="border border-border rounded" data-testid={`ce-row-${i}`} data-contract-id={c.id}>
              <div className="flex flex-wrap items-center gap-2 px-2 py-1">
                <button type="button" className="text-left flex-1 min-w-0 hover:text-accent" aria-expanded={isOpen}
                        aria-label={`${isOpen ? 'Close' : 'Open'} ${rowName(c, type)}`}
                        onClick={() => setOpen(isOpen ? null : i)}>
                  {rowSummary(rec, type, partyLabel, currency)}
                </button>
                {type === 'ppa' && <DispatchChip verdict={verdict(i)} ticked={rec.changes_dispatch === true} />}
                {edited && <span className={CHIP} data-testid="ce-unsaved">Not saved yet</span>}
                {updateOf('contract', c.id) && <span className={WARN_CHIP} data-testid="ce-update-chip">Update available</span>}
                {left.length > 0 && (
                  <button type="button" className={ACTION} data-testid="ce-row-missing" onClick={() => setOpen(i)}>
                    Missing: {left.join(', ')} ›</button>)}
              </div>
              {isOpen && (
                <ContractForm contract={c} index={i} type={type} ctx={ctx}
                              verdict={verdict(i)} retry={() => { void designer.refetch() }} errors={errors.get(i) ?? []}
                              illustrative={illustrativePrices(c)}
                              notice={(() => {
                                const u = updateOf('contract', c.id)
                                const stored = (JSON.parse(baseline ?? '[]') as CommercialContract[]).find(x => x.id === c.id)
                                return u && stored && (
                                  <LibraryUpdateNotice entry={u} current={stored as unknown as Record<string, unknown>}
                                                       blocked={away && 'Save or discard the changes first, then update.'}
                                                       onUpdate={applyUpdate} />)
                              })()}
                              set={(f, v, t) => edit(contracts.map((x, j) => (j === i ? setField(x, f, v, t) : x)))}
                              onRemove={() => remove(i)} />)}
              {!isOpen && (errors.get(i)?.length ?? 0) > 0 && (
                <p className="px-2 pb-1 text-danger">This contract was refused: open it to see why.</p>)}
            </li>
          )
        })}
      </ul>
      {contracts.length === 0 && <p className="text-muted">No contracts yet. Add one below.</p>}
      {removed && (
        <p role="status" data-testid="ce-removed">Removed {rowName(removed.contract, contractType(removed.contract))}.{' '}
          <button type="button" className={ACTION} onClick={undoRemove}>Undo</button></p>)}
      {dirty && (
        <p className="text-warn" data-testid="ce-dirty">Unsaved changes: Save keeps them, Discard returns to the stored contracts.{' '}
          <button type="button" className={ACTION} onClick={discard}>Discard</button></p>)}
      <div className="flex flex-wrap items-center gap-2 [&>button]:shrink-0">
        <label>Add a{' '}
          <select aria-label="New contract type" className={input} value={newType}
                  onChange={e => setNewType(e.target.value as ContractType)}>
            {CONTRACT_TYPES.map(t => <option key={t} value={t}>{TYPE_WORDS[t]}</option>)}</select></label>
        <button type="button" className={ACTION} onClick={() => {
          edit([...contracts, blankContract(newType, nextContractId(contracts, newType), site)], true)
          setOpen(contracts.length); setRemoved(null)
        }}>Add contract</button>
        <button type="button" className="px-2 py-1 rounded bg-accent text-on-accent"
                onClick={() => { void saveContracts() }}>Save the contracts</button>
        {fillRefusal && <span role="alert" className="text-danger min-w-[16rem] flex-1" data-testid="ce-fill-refusal">{fillRefusal}</span>}
        <button type="button" className={ACTION} onClick={() => { void reload() }}>
          Reload the contracts</button>
      </div>
      <ConnectionEditor key={cfg.connection?.library_ref?.version ?? 'none'} current={cfg.connection} series={ctx.series} errors={errors.get(CONNECTION) ?? []}
                        notice={(dirtyConn) => {
                          const u = updateOf('connection')
                          return u && cfg.connection && (
                            <LibraryUpdateNotice entry={u} current={cfg.connection as unknown as Record<string, unknown>}
                                                 blocked={dirtyConn ? 'Save or discard the changes first, then update.' : undefined}
                                                 onUpdate={applyUpdate} />)
                        }}
                        onSave={conn => save({ connection: conn }, 'The connection agreement')} />
    </div>
  )
}

/** One contract's editor, by its type (PPA, CfD, demand response, lease, EaaS, retail). */
function ContractForm({ contract, index, type, ctx, verdict, retry, errors, illustrative, notice, set, onRemove }: {
  contract: CommercialContract; index: number; type: ContractType | null; ctx: FieldCtx
  verdict: Verdict; retry: () => void; errors: string[]; illustrative: Set<string>; notice?: ReactNode
  set: (f: FieldSpec, v: unknown, t: ContractType) => void; onRemove: () => void
}) {
  const rec = contract as unknown as Record<string, unknown>
  const label = `Contract ${contract.id || index + 1}`
  // An untagged (P0-era) contract by its fields; an unknown tag is shown
  // read-only and kept unchanged (WP3.7c review #5).
  if (!type) return (
    <div className="px-2 pb-2 space-y-1" data-testid={`ce-contract-${index}`}>
      <p className="text-muted">A contract type this editor does not know: kept as stored.</p>
      <Errors list={errors} />
      <button type="button" className={ACTION} aria-label={`Remove ${label}`} onClick={onRemove}>Remove</button>
    </div>)
  const fields = CONTRACT_FIELDS[type].filter(f => (!f.when || f.when(rec)))
  // A PPA's dispatch box shows only where the solve can bind it; a stored tick the rule refuses stays shown, flagged.
  // Unknown (the assets not read yet): the stored box only, never a guess either way.
  const shown = fields.filter(f => f.key !== 'changes_dispatch' || verdict === null || rec.changes_dispatch === true)
  return (
    <fieldset className="px-2 pb-2 space-y-1" data-testid={`ce-contract-${index}`} data-contract-id={contract.id}>
      <legend className="sr-only">{rowName(contract, type)}</legend>
      <h4 className="font-semibold">{TYPE_WORDS[type]}</h4>
      {contract.library_ref && <LibrarySource ref_={contract.library_ref} />}
      {notice}
      {shown.map(f => (
        <Field key={f.key} spec={f} contract={rec} type={type} label={label} ctx={ctx}
               illustrative={illustrative.has(f.key)} set={v => set(f, v, type)} />))}
      {type === 'ppa' && <DispatchNote verdict={verdict} ticked={rec.changes_dispatch === true} retry={retry} />}
      {illustrative.size > 0 && (
        <p className="text-muted" data-testid="ce-illustrative-key">
          Illustrative EU default: a value inside a published range, not your contract's. Replace it with your own.</p>)}
      <Errors list={errors} />
      <div className="flex flex-wrap items-start gap-3">
        <button type="button" className={ACTION} aria-label={`Remove ${label}`} onClick={onRemove}>Remove</button>
        <SaveToLibrary kind="contract" what={rowName(contract, type)} item={rec} suggest={contract.id || ''}
                       illustrative={Array.from(illustrative)} />
      </div>
    </fieldset>
  )
}

/** A PPA's dispatch verdict: null when it can bind, its refusal, or not known yet. */
type Verdict = DispatchRefusal | null | 'checking' | 'unread'

function DispatchChip({ verdict, ticked }: { verdict: Verdict; ticked: boolean }) {
  if (verdict === 'checking' || verdict === 'unread') return null
  // A stored tick the rule refuses is flagged on the row too (K7a review #2).
  if (ticked && verdict !== null) return (
    <span className={WARN_CHIP} data-testid="ce-dispatch-chip">
      {DISPATCH_WORDS.refusedChip}</span>)
  return <span className={CHIP} data-testid="ce-dispatch-chip">
    {ticked && verdict === null ? DISPATCH_WORDS.changes : DISPATCH_WORDS.settles}</span>
}

function DispatchNote({ verdict, ticked, retry }: { verdict: Verdict; ticked: boolean; retry: () => void }) {
  const refusal = verdict
  if (refusal === 'checking') return <p className="text-muted" data-testid="ce-dispatch-note">{DISPATCH_WORDS.checking}</p>
  if (refusal === 'unread') return (
    <p className="text-danger" data-testid="ce-dispatch-note" role="alert">{DISPATCH_WORDS.unread}{' '}
      <button type="button" className={ACTION} onClick={retry}>Retry</button></p>)
  if (refusal === null) return <p className="text-muted" data-testid="ce-dispatch-note">{DISPATCH_WORDS.eligible}</p>
  return (
    <p className={ticked ? 'text-warn' : 'text-muted'} data-testid="ce-dispatch-note">
      {DISPATCH_WORDS.ineligible(DISPATCH_REASON_WORDS[refusal])}
      {ticked && <> {DISPATCH_WORDS.storedButRefused}</>}</p>)
}
