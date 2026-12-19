// Results → Investment → Library (IC P3 WP3.7a): the org's Library — tariffs,
// contracts and connection agreements (versions, what the project pins, the
// item as JSON with a summary), a URDB tariff import, and price / meter series
// uploads. "Attach as import tariff" follows the P2 rule: an inline tariff that
// is not this item is never replaced silently (a confirm dialog).
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  commercialApi, libraryApi, type LibraryItemKind, type MeterDataResult, type UrdbImportResult,
} from '../../../api/commercial'
import type { LibraryItemRef, Tariff } from '../../../api/types'
import { Dialog } from '../../../components/Dialog'
import { useUIStore } from '../../../store/uiStore'
import { withReturnFrom } from '../../../layout/flowNavigation'
import { nk } from '../../../utils/queryKeys'
import { formatApiDetail } from '../../../api/client'
import { pinnedVersions, replacesInline, urdbRate, type RateChoice } from './libraryModel'
import { LibraryReferences } from './LibraryReferences'
import { DayAheadPrices } from './DayAheadPrices'
import { CaisoOasisPrices } from './CaisoOasisPrices'
import { isPlaceholder } from './contractModel'

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'
const KINDS: Array<{ id: LibraryItemKind; label: string }> = [
  { id: 'tariff', label: 'Tariffs' }, { id: 'contract', label: 'Contracts' },
  { id: 'connection_agreement', label: 'Connection agreements' },
]

/** The server's reason, whatever its shape — a string, `{message}`, or
 *  FastAPI's validation list (WP3.7a review #5). */
function detailText(e: unknown): string {
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (d != null) return formatApiDetail(d)
  return e instanceof Error ? e.message : 'the request failed'
}

function tariffSummary(t: Tariff): string {
  const kinds = t.items.map(i => `${i.id} (${i.kind})`).join(', ')
  const partial = t.unsupported_fields?.length
    ? `; NOT imported: ${t.unsupported_fields.join(', ')} (the bill is marked incomplete)` : ''
  return `${t.name} — ${t.jurisdiction}, from ${t.valid_from}; items: ${kinds}${partial}`
}

/** A contract's or agreement's one-line summary (the JSON has the rest). */
function itemSummary(kind: LibraryItemKind, p: Record<string, unknown>): string {
  if (kind === 'tariff') return tariffSummary(p as unknown as Tariff)
  if (kind === 'connection_agreement') {
    return `${String(p.kind)} connection, import cap ${String(p.import_cap_mw)} MW${
      p.export_cap_mw != null ? `, export cap ${String(p.export_cap_mw)} MW` : ''}, from ${String(p.available_from)}${
      p.capacity_fee ? ', with a capacity fee' : ''}`
  }
  const parties = ['seller', 'buyer', 'lessor', 'lessee', 'provider', 'customer', 'retailer',
                   'counterparty', 'generator_owner'].filter(k => p[k])
    .map(k => `${k.replace(/_/g, ' ')} ${isPlaceholder(p[k]) ? '(to fill in)' : String(p[k])}`)
  const money = ['price', 'strike', 'annual_payment', 'fee_eur_per_mwh', 'fee_eur_per_year',
                 'availability_eur_per_mw_year'].filter(k => p[k] != null).map(k => `${k.replace(/_/g, ' ')} ${String(p[k])}`)
  return `${String(p.type ?? 'contract').toUpperCase()}${p.kind ? ` (${String(p.kind)})` : ''}: ${
    [...parties, ...money].join(', ')}${p.tenor_years ? `; ${String(p.tenor_years)} years` : ''}`
}

function ItemView({ kind, refItem, onAttach, onStart, startVersion }: {
  kind: LibraryItemKind; refItem: LibraryItemRef; onAttach: (ref: LibraryItemRef) => void
  /** "Use as a starting point": a contract copied into the project's contracts. */
  onStart?: (ref: LibraryItemRef, payload: Record<string, unknown>) => void
  /** The version to show first (a linked pin); the latest when it is not one of this item's. */
  startVersion?: number
}) {
  const project = useUIStore(s => s.currentProject)
  const [version, setVersion] = useState(
    startVersion && startVersion >= 1 && startVersion <= refItem.version ? startVersion : refItem.version)
  const item = useQuery({ queryKey: nk(project, 'library', 'item', kind, refItem.id, version),
                          queryFn: () => libraryApi.getItem(kind, refItem.id, version) })
  const commercial = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                                queryFn: () => commercialApi.getCommercial() })
  const pins = pinnedVersions(commercial.data, kind, refItem.id)
  return (
    <div className="space-y-2 border border-border rounded p-2" data-testid="lib-item-view">
      <div className="flex flex-wrap items-center gap-2">
        <strong>{refItem.id}</strong>
        <label>version{' '}
          <select aria-label={`Version of ${refItem.id}`} className={input} value={version}
                  onChange={e => setVersion(Number(e.target.value))}>
            {Array.from({ length: refItem.version }, (_, i) => refItem.version - i).map(v => (
              <option key={v} value={v}>v{v}{v === refItem.version ? ' (latest)' : ''}</option>))}
          </select>
        </label>
        {pins.length > 0 && (
          <span className="text-muted" data-testid="lib-pinned">
            pinned by this project: {pins.map(v => `v${v}`).join(', ')}
            {pins.some(v => v !== refItem.version) ? ' (a newer version exists)' : ''}
          </span>
        )}
        {kind === 'tariff' && item.data && (
          <button type="button" className="underline" onClick={() => onAttach(item.data.ref)}>
            Attach v{item.data.ref.version} as the import tariff</button>
        )}
        {kind === 'contract' && item.data && onStart && (
          <button type="button" className="underline"
                  onClick={() => onStart(item.data.ref, item.data.payload as Record<string, unknown>)}>
            Use v{item.data.ref.version} as a starting point</button>
        )}
      </div>
      {item.isError && <p role="alert" className="text-danger">{detailText(item.error)}</p>}
      {item.data && (
        <>
          {item.data.meta?.source === 'illustrative' && (
            <p className="text-warn" data-testid="lib-illustrative">
              Illustrative EU default: its prices are a starting point, not market data.</p>
          )}
          <p data-testid="lib-item-summary">{itemSummary(kind, item.data.payload as Record<string, unknown>)}</p>
          <details>
            <summary>JSON</summary>
            <pre className="text-[10px] overflow-auto max-h-64">
              {JSON.stringify(item.data.payload, null, 2)}</pre>
          </details>
          {Object.keys(item.data.meta ?? {}).length > 0 && (
            <p className="text-muted">Source: {String(item.data.meta.source ?? '—')}
              {item.data.meta.provider ? ` (${String(item.data.meta.provider)})` : ''}</p>
          )}
        </>
      )}
    </div>
  )
}

function UrdbImport({ onDone }: { onDone: () => void }) {
  const [file, setFile] = useState<unknown>(null)
  const [choice, setChoice] = useState<RateChoice | null>(null)
  const [index, setIndex] = useState<number | undefined>(undefined)
  const [name, setName] = useState('')
  const [validFrom, setValidFrom] = useState('')
  const [cyclic, setCyclic] = useState(false)
  const [refusals, setRefusals] = useState<Array<{ field: string; reason: string }>>([])
  const [result, setResult] = useState<UrdbImportResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // A new rate is a new import: the last one's refusals never carry over to
  // it ("Import without them" consents only to refusals shown; round 2 R2-1).
  const pick = (data: unknown, i?: number) => {
    setIndex(i); setChoice(urdbRate(data, i)); setRefusals([]); setError(null); setResult(null)
  }
  const run = async (acceptPartial: boolean) => {
    if (choice?.kind !== 'rate') return
    setBusy(true); setError(null); setResult(null)
    try {
      const out = await libraryApi.importUrdb({ urdb_response: choice.rate, name: name.trim(),
        cyclic_year: cyclic, accept_partial: acceptPartial, valid_from: validFrom || null })
      setResult(out); setRefusals([]); onDone()
    } catch (e) {
      const d = (e as { response?: { status?: number; data?: { detail?: unknown } } })?.response
      const detail = d?.data?.detail as { code?: string; refusals?: Array<{ field: string; reason: string }> } | undefined
      if (d?.status === 422 && detail?.code === 'urdb_refused') setRefusals(detail.refusals ?? [])
      setError(detailText(e))
    } finally { setBusy(false) }
  }
  return (
    <section aria-labelledby="lib-urdb" className="space-y-1">
      <h4 id="lib-urdb" className="font-semibold">Import a URDB tariff</h4>
      <label>URDB or OpenEI JSON file{' '}
        <input type="file" accept="application/json,.json" disabled={busy}
               onChange={async e => {
                 const f = e.target.files?.[0]
                 setResult(null); setError(null); setRefusals([])
                 if (!f) return
                 try { const data = JSON.parse(await f.text()); setFile(data); pick(data) }
                 catch { setChoice({ kind: 'error', message: 'the file is not JSON' }) }
               }} />
      </label>
      {choice?.kind === 'error' && <p role="alert" className="text-danger">{choice.message}</p>}
      {(choice?.kind === 'choose' || (choice?.kind === 'rate' && choice.rates)) && (
        // Stays visible once a rate is picked, so the choice can be seen and
        // changed (WP3.7a review #2).
        <label className="block">The file holds several rates; pick one{' '}
          {/* Fixed while an import is in flight: its refusals are that rate's (round 3). */}
          <select aria-label="Rate" className={input} value={index ?? ''} disabled={busy}
                  onChange={e => pick(file, e.target.value === '' ? undefined : Number(e.target.value))}>
            <option value="">choose…</option>
            {(choice.rates ?? []).map(r => <option key={r.index} value={r.index}>{r.label}</option>)}
          </select>
        </label>
      )}
      {choice?.kind === 'rate' && (
        <div className="flex flex-wrap items-center gap-2">
          <label>Library name <input className={input} maxLength={128}
                                     value={name} onChange={e => setName(e.target.value)} /></label>
          <label>valid from <input type="date" aria-label="Valid from (when the rate has no start date)"
                                   className={input} value={validFrom}
                                   onChange={e => setValidFrom(e.target.value)} /></label>
          <label className="flex items-center gap-1">
            <input type="checkbox" checked={cyclic} onChange={e => setCyclic(e.target.checked)} />
            ratchet lookback wraps within the rate year</label>
          <button type="button" className="underline" disabled={!name.trim() || busy}
                  onClick={() => run(false)}>Import</button>
        </div>
      )}
      {refusals.length > 0 && (
        <div role="alert" className="text-danger" data-testid="lib-urdb-refusals">
          <p>These URDB fields cannot be imported:</p>
          <ul className="pl-3 list-disc">{refusals.map(r => <li key={r.field}>{r.field}: {r.reason}</li>)}</ul>
          <button type="button" className="underline" disabled={busy} onClick={() => run(true)}>
            Import without them (the bill is then marked incomplete)</button>
        </div>
      )}
      {error && refusals.length === 0 && <p role="alert" className="text-danger">{error}</p>}
      {result && (
        <p role="status" className="text-success" data-testid="lib-urdb-done">
          Imported as {result.ref.id} v{result.ref.version}
          {result.unsupported_fields.length ? `; not imported: ${result.unsupported_fields.join(', ')}` : ''}
          {result.notes.length ? `; notes: ${result.notes.join(', ')}` : ''}.</p>
      )}
    </section>
  )
}

function SeriesPanel() {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const series = useQuery({ queryKey: nk(project, 'library', 'series'),
                            queryFn: () => libraryApi.listSeries() })
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'price' | 'meter'>('price')
  const [unit, setUnit] = useState('')
  const [settlement, setSettlement] = useState('15min')
  const [label, setLabel] = useState('start')
  const [tz, setTz] = useState('')
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const [meter, setMeter] = useState<MeterDataResult | null>(null)

  const upload = async () => {
    if (!file) return
    setMessage(null); setMeter(null)
    try {
      if (kind === 'price') {
        const ref = await libraryApi.uploadSeries(file, { name: name.trim(), timezone: tz || null })
        setMessage({ tone: 'ok', text: `Stored as ${ref.id} v${ref.version}.` })
      } else {
        const out = await libraryApi.uploadMeterData(file, { name: name.trim(), unit, settlement,
                                                               label, timezone: tz || null })
        setMeter(out)
        setMessage({ tone: 'ok', text: `Stored as ${out.ref.id} v${out.ref.version}.` })
      }
      await qc.invalidateQueries({ queryKey: nk(project, 'library', 'series') })
    } catch (e) {
      const d = (e as { response?: { status?: number; data?: { detail?: { code?: string } } } })?.response
      setMessage({ tone: 'error', text: d?.status === 409 && d.data?.detail?.code === 'meter_meta_conflict'
        ? `This data is already stored under that name with other settings: ${detailText(e)}`
        : detailText(e) })
    }
  }
  return (
    <section aria-labelledby="lib-series" className="space-y-1">
      <h4 id="lib-series" className="font-semibold">Series</h4>
      {series.isError && <p role="alert" className="text-danger">{detailText(series.error)}</p>}
      <ul className="pl-3 list-disc" data-testid="lib-series-list">
        {(series.data ?? []).map(s => (
          <li key={`${s.id}:${s.version}`}>{s.id} v{s.version} ({s.source}{s.provider ? `, ${s.provider}` : ''})</li>
        ))}
        {series.data?.length === 0 && <li className="text-muted">No series yet.</li>}
      </ul>
      <DayAheadPrices />
      <CaisoOasisPrices />
      <fieldset className="space-y-1 border border-border rounded p-1">
        <legend>Upload</legend>
        <div className="flex flex-wrap gap-2 items-center">
          <label>kind <select aria-label="Series kind" className={input} value={kind}
                              onChange={e => setKind(e.target.value as 'price' | 'meter')}>
            <option value="price">price series</option><option value="meter">meter data</option></select></label>
          <label>file <input type="file" aria-label="Series file" accept=".csv,.xlsx"
                             onChange={e => setFile(e.target.files?.[0] ?? null)} /></label>
          <label>name <input aria-label="Series name" className={input} value={name} maxLength={128}
                             onChange={e => setName(e.target.value)} /></label>
          <label>time zone <input aria-label="Time zone of the file (blank: the snapshot clock)"
                                  className={input} value={tz} placeholder="Europe/Berlin"
                                  onChange={e => setTz(e.target.value)} /></label>
          {kind === 'meter' && (
            <>
              <label>unit <select aria-label="Meter unit" className={input} value={unit}
                                  onChange={e => setUnit(e.target.value)}>
                <option value="">choose…</option><option value="kW">kW</option>
                <option value="W">W</option><option value="kWh_per_interval">kWh per interval</option>
              </select></label>
              <label>settlement <select aria-label="Meter settlement" className={input} value={settlement}
                                        onChange={e => setSettlement(e.target.value)}>
                <option value="15min">15 min</option><option value="30min">30 min</option>
                <option value="h">hourly</option></select></label>
              <label>timestamps label <select className={input} value={label}
                                              onChange={e => setLabel(e.target.value)}>
                <option value="start">interval start</option><option value="end">interval end</option></select></label>
            </>
          )}
          <button type="button" className="underline"
                  disabled={!file || !name.trim() || (kind === 'meter' && !unit)} onClick={upload}>
            Upload</button>
        </div>
        {kind === 'meter' && !unit && <p className="text-muted">A meter file needs its unit: a kWh file read as kW is 4× low at 15 minutes.</p>}
      </fieldset>
      {message && <p role="status" className={message.tone === 'ok' ? 'text-success' : 'text-danger'}>
        {message.text}</p>}
      {meter && (
        <div data-testid="lib-meter-result" className="text-muted">
          <p>Monthly peaks (kW): {Object.entries(meter.meter_history_peaks_kw).map(([m, v]) => `${m} ${v.toFixed(1)}`).join(', ') || '—'}</p>
          {meter.notes.length > 0 && <p>Notes: {meter.notes.join(', ')}</p>}
          <p>{meter.help}</p>
        </div>
      )}
    </section>
  )
}

/** `onOpenInputs`: where the attached item went. The workspace-level page sets it;
 *  where the browser sits beside its inputs it is left out. */
export default function LibraryBrowser({ onOpenInputs }: { onOpenInputs?: (block: 'prices' | 'contracts') => void } = {}) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [kind, setKind] = useState<LibraryItemKind>('tariff')
  const [openId, setOpenId] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<LibraryItemRef | null>(null)
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const items = useQuery({ queryKey: nk(project, 'library', 'items', kind),
                           queryFn: () => libraryApi.listItems(kind) })
  // The open item follows the list: a new version imported shows at once (review #6).
  const open = (items.data ?? []).find(r => r.id === openId) ?? null

  // "Update it there ›" from the document dialog: open that item at that version, once.
  const focus = useUIStore(s => s.libraryFocus)
  const [startVersion, setStartVersion] = useState<number | undefined>(undefined)
  const scrollToItem = useRef(false)
  const itemView = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!focus) return
    const kinds: string[] = KINDS.map(k => k.id)
    if (kinds.includes(focus.kind)) {
      setKind(focus.kind as LibraryItemKind); setOpenId(focus.id)
      setStartVersion(focus.version); scrollToItem.current = true
    }
    useUIStore.getState().clearLibraryFocus()
  }, [focus])
  useEffect(() => {
    if (open && scrollToItem.current) {
      scrollToItem.current = false
      itemView.current?.scrollIntoView?.({ block: 'center' })
    }
  }, [open])

  const attach = async (ref: LibraryItemRef) => {
    setMessage(null)
    try {
      await commercialApi.saveCommercial({ import_tariff_ref: ref, import_tariff: null,
                                           import_tariff_id: null } as never)
      setMessage({ tone: 'ok', text: `The project's import tariff is now ${ref.id} v${ref.version}. Re-solve for a new dispatch.` })
      await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
      await qc.invalidateQueries({ queryKey: nk(project, 'results') })
    } catch (e) {
      setMessage({ tone: 'error', text: `The tariff could not be attached: ${detailText(e)}` })
    }
  }
  // The copy is added in section 7b, Contracts & PPAs, unsaved; that editor says what to fill in.
  // "Back to Commercial library" returns to this item at this version (UX 27 on S2b).
  const startFrom = (ref: LibraryItemRef, payload: Record<string, unknown>) => {
    setMessage(null)
    withReturnFrom(() => {
      useUIStore.getState().startContractFrom({ ref, payload })
      onOpenInputs?.('contracts')
    }, 'Commercial library')
    useUIStore.getState().focusLibraryItem({ kind: ref.kind, id: ref.id, version: ref.version })
  }
  const requestAttach = async (ref: LibraryItemRef) => {
    setMessage(null)
    try {
      const commercial = await qc.fetchQuery({ queryKey: nk(project, 'commercial', 'config'),
                                               queryFn: () => commercialApi.getCommercial(), staleTime: 0 })
      if (replacesInline(commercial)) setConfirm(ref)
      else await attach(ref)
    } catch (e) {
      // Nothing is lost silently, a failed read included (review #4).
      setMessage({ tone: 'error', text: `The tariff could not be attached: ${detailText(e)}` })
    }
  }

  return (
    <div className="space-y-4 text-[11px]" data-testid="library-browser">
      <div role="radiogroup" aria-label="Library item kind" className="flex gap-2">
        {KINDS.map(k => (
          <label key={k.id} className="flex items-center gap-1">
            <input type="radio" name="lib-kind" checked={kind === k.id}
                   onChange={() => { setKind(k.id); setOpenId(null); setStartVersion(undefined); setMessage(null) }} />{k.label}</label>
        ))}
      </div>
      {message && <p role="status" className={message.tone === 'ok' ? 'text-success' : 'text-danger'}>
        {message.text}
        {message.tone === 'ok' && onOpenInputs && (
          <>{' '}<button type="button" className="underline" onClick={() => onOpenInputs('prices')}>
            Open Prices &amp; tariffs</button></>
        )}</p>}
      {items.isError && <p role="alert" className="text-danger">{detailText(items.error)}</p>}
      <ul className="space-y-1" data-testid="lib-items">
        {(items.data ?? []).map(r => (
          <li key={r.id} className="flex items-center gap-2">
            <button type="button" className="underline" aria-expanded={openId === r.id}
                    onClick={() => { setStartVersion(undefined); setOpenId(openId === r.id ? null : r.id) }}>{r.id}</button>
            <span className="text-muted">v{r.version}</span>
          </li>
        ))}
        {items.data?.length === 0 && <li className="text-muted">No items of this kind yet.</li>}
      </ul>
      {open && (
        <div ref={itemView}>
          <ItemView key={`${kind}:${open.id}:${open.version}`} kind={kind} refItem={open}
                    startVersion={openId === open.id ? startVersion : undefined}
                    onAttach={r => { void requestAttach(r) }}
                    onStart={onOpenInputs ? startFrom : undefined} />
        </div>
      )}
      {kind === 'tariff' && (
        <UrdbImport onDone={() => { void qc.invalidateQueries({ queryKey: nk(project, 'library', 'items', 'tariff') }) }} />
      )}
      <SeriesPanel />
      <LibraryReferences />
      <Dialog open={confirm !== null} onClose={() => setConfirm(null)}
              title="Replace the project's import tariff?"
              panelClassName="bg-bg rounded-card shadow-2xl w-[440px] max-w-[95vw] p-4 space-y-3">
        <p className="text-[11px]">
          The project has its own import tariff, which is not this Library item. Attaching{' '}
          {confirm?.id} v{confirm?.version} replaces it; the project's copy is not kept.</p>
        <div className="flex justify-end gap-2">
          <button type="button" className="text-[11px] px-2 py-1" onClick={() => setConfirm(null)}>Cancel</button>
          <button type="button" className="text-[11px] px-2 py-1 rounded bg-accent text-on-accent"
                  onClick={async () => { const r = confirm!; setConfirm(null); await attach(r) }}>
            Replace it</button>
        </div>
      </Dialog>
    </div>
  )
}
