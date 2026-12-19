// CAISO OASIS prices (LG-11 slice 2, UI follow-up): the user's own downloaded LMP file
// (CSV or one-CSV zip) lands in the org Library. Nothing is fetched from CAISO; the route
// is the one in api/marketPrices.ts, next to the ENTSO-E day-ahead fetch.
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { marketPricesApi, type CaisoMarket, type CaisoResult } from '../../../api/marketPrices'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { librarySeriesLabel } from '../../../plainNames'
import { readOnlyMessage, READ_ONLY_MUTATION_MESSAGE } from '../../../utils/mutationGuard'

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'

/** Every server refusal in words (string or `{kind, message}` detail), opening with the field it
 *  is about; never an object, a path or a status code. */
function refusalText(e: unknown): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  let msg = ''
  let kind = ''
  let columns: string[] = []
  if (typeof detail === 'string') msg = detail
  else if (detail && typeof detail === 'object') {
    const d = detail as { message?: unknown; kind?: unknown; columns?: unknown }
    if (Array.isArray(d.columns)) columns = d.columns.filter((c): c is string => typeof c === 'string')
    if (typeof d.message === 'string') msg = d.message
    if (typeof d.kind === 'string') kind = d.kind
  }
  msg = msg.trim()
  if (kind === 'caiso_missing_column') {
    const list = columns
    const what = list.length === 0 ? 'columns'
      : list.length === 1 ? `the ${list[0]} column`
      : list.length <= 3 ? `the ${list.join(', ')} columns`
      : `the ${list.slice(0, 3).join(', ')} and ${list.length - 3} more columns`
    return `File: it is missing ${what} of an OASIS LMP file. `
      + 'Download PRC_LMP (day-ahead) or PRC_INTVL_LMP (real-time) from OASIS and add it.'
  }
  if (!msg) return 'File: the file could not be added. Try again in a moment.'
  if (/^fetched\b/i.test(msg)) return `Download date: ${msg} Enter the day you downloaded the file.`
  if (kind === 'caiso_bad_request') return `OASIS node or market: ${msg}`
  if (kind === 'caiso_body_too_large') return `File: ${msg}`
  if (kind.startsWith('caiso_')) return `File: ${msg} Download the file again from OASIS and add it.`
  return msg
}

/** A stored step in words: PT1H → "hourly", PT5M → "5 min". */
function resolutionWords(iso: string): string {
  if (iso === 'PT1H') return 'hourly'
  const m = /^PT(\d+)M$/.exec(iso)
  return m ? `${m[1]} min` : iso
}

/** The fixed meaning of what is stored (the route's contract), whatever the file held. */
const MEANING: Record<CaisoMarket, string> = {
  DAM: 'stored as a day-ahead price, nominal USD/MWh',
  RTM: 'stored as a real-time price (not a day-ahead price), nominal USD/MWh',
}

/** A real calendar day written like 2026-12-19. */
function isDay(v: string): boolean {
  const d = new Date(`${v}T00:00:00Z`)
  return /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v
}

/** The UTC date: the server refuses a download date after UTC today. */
function today(): string {
  return new Date().toISOString().slice(0, 10)
}

/** One panel per project: a switch remounts it, so a file, node or late answer of the old project
 *  can never reach the new one. */
export function CaisoOasisPrices() {
  const project = useUIStore(s => s.currentProject)
  return <CaisoOasisForm key={project ?? ''} />
}

function CaisoOasisForm() {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const qc = useQueryClient()
  const key = nk(project, 'market-prices')
  const info = useQuery({ queryKey: key, enabled: !!project,
                          queryFn: () => marketPricesApi.project(project as string) })
  const [market, setMarket] = useState<CaisoMarket>('DAM')
  const [node, setNode] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [fetched, setFetched] = useState(today)
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)
  const [landed, setLanded] = useState<CaisoResult | null>(null)

  if (!project || !info.data) return null
  const viewOnly = readOnly || !info.data.can_fetch
  const blocked = readOnly ? (readOnlyMessage(readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE)
    : !info.data.can_fetch ? 'You can view this project but not add prices to its Library.' : null
  const nodeOk = /^[A-Za-z0-9_.-]{1,48}$/.test(node.trim())
  const nodeError = node !== '' && !nodeOk ? 'use 1–48 letters, digits, "_", "-" or ".".' : null
  const dateOk = isDay(fetched) && fetched <= today()
  const ready = nodeOk && !!file && dateOk && !viewOnly && !busy

  const upload = async () => {
    if (!file || !ready) return
    setBusy(true); setRefusal(null); setLanded(null)
    try {
      const out = await marketPricesApi.uploadCaisoOasis(project, market, node.trim(), file, fetched)
      setLanded(out)
      window.setTimeout(() => setLanded(cur => (cur === out ? null : cur)), 12000)
      await qc.invalidateQueries({ queryKey: nk(project, 'library', 'series') })
    } catch (e) {
      setRefusal(refusalText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <fieldset className="space-y-1 border border-border rounded p-1" data-testid="caiso-prices"
              disabled={viewOnly}>
      <legend>CAISO OASIS prices (your own download)</legend>
      <p className="text-muted">Download an LMP file from CAISO OASIS yourself, then add it here.
        Use PRC_LMP for day-ahead or PRC_INTVL_LMP for real-time, as the CSV or its zip.
        Nothing is fetched from CAISO.</p>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col">Market
          <select className={input} value={market} data-testid="caiso-market"
                  onChange={e => { setMarket(e.target.value as CaisoMarket); setLanded(null) }}>
            <option value="DAM">Day-ahead (DAM)</option>
            <option value="RTM">Real-time (RTM)</option>
          </select>
        </label>
        <label className="flex flex-col">OASIS node
          <input className={`${input} w-44`} value={node} spellCheck={false} maxLength={48}
                 placeholder="e.g. TH_NP15_GEN-APND" aria-invalid={node !== '' && !nodeOk}
                 aria-describedby="caiso-node-hint" data-testid="caiso-node"
                 onChange={e => setNode(e.target.value)} />
        </label>
        <label className="flex flex-col">Downloaded file (CSV or zip)
          <input type="file" accept=".csv,.zip,text/csv,application/zip" className={input}
                 data-testid="caiso-file" onChange={e => { setFile(e.target.files?.[0] ?? null); setRefusal(null) }} />
        </label>
        <label className="flex flex-col">Download date
          <input className={`${input} w-24`} inputMode="numeric" value={fetched} placeholder="YYYY-MM-DD"
                 aria-invalid={!dateOk} aria-describedby="caiso-date-hint" data-testid="caiso-date"
                 onChange={e => setFetched(e.target.value)} />
        </label>
        <button type="button" className="underline disabled:opacity-40" data-testid="caiso-add"
                disabled={!ready} onClick={upload}>Add CAISO prices</button>
      </div>
      <div className="text-muted space-y-0.5">
        <p id="caiso-node-hint">The node's name as in the file's NODE column: 1–48 letters, digits, "_", "-" or ".".</p>
        <p id="caiso-date-hint" className={dateOk ? undefined : 'text-danger'}>{dateOk
          ? 'Download date: the day you downloaded the file, like 2026-12-19 (UTC).'
          : `Download date: use the form 2026-12-19, no later than ${today()} (UTC).`}</p>
        <p>{market === 'DAM' ? 'Day-ahead (DAM)' : 'Real-time (RTM)'} prices are {MEANING[market]}.</p>
        {nodeError && <p className="text-danger">OASIS node: {nodeError}</p>}
        {blocked && <p data-testid="caiso-blocked">{blocked}</p>}
      </div>
      {busy && <p role="status">Reading the file…</p>}
      {refusal && <p role="alert" className="text-danger" data-testid="caiso-refusal">{refusal}</p>}
      {landed && (
        <p role="status" className="text-success" data-testid="caiso-landed">
          Stored as {landed.label ? `${landed.label} (version ${landed.ref.version})` : librarySeriesLabel(landed.ref.id, landed.ref.version)}: {landed.market === 'DAM' ? 'Day-ahead (DAM)' : 'Real-time (RTM)'}
          {' '}· node {landed.node} · {landed.rows} prices, {landed.first} to {landed.last}
          {' '}· {resolutionWords(landed.resolution)} · downloaded {landed.fetched} · {MEANING[landed.market]}
        </p>
      )}
    </fieldset>
  )
}
