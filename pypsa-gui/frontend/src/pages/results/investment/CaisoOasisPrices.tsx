// CAISO OASIS prices (LG-11 slice 2, UI follow-up): the user's own downloaded LMP file
// (CSV or one-CSV zip) lands in the org Library. Nothing is fetched from CAISO; the route
// is the one in api/marketPrices.ts, next to the ENTSO-E day-ahead fetch.
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { marketPricesApi, type CaisoMarket, type CaisoResult } from '../../../api/marketPrices'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { readOnlyMessage, READ_ONLY_MUTATION_MESSAGE } from '../../../utils/mutationGuard'

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'

function refusalText(e: unknown): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (detail && typeof detail === 'object' && 'message' in detail) {
    return String((detail as { message: unknown }).message)
  }
  if (typeof detail === 'string') return detail
  return 'The file could not be read. Try again.'
}

/** What the stored series means, in words (the semantics the route binds). */
const SEMANTICS: Record<CaisoMarket, string> = {
  DAM: 'day-ahead price, USD/MWh, nominal, hourly, interval start (UTC)',
  RTM: 'real-time price (not a day-ahead price), USD/MWh, nominal, interval start (UTC)',
}

function today(): string {
  return new Date().toISOString().slice(0, 10)
}

export function CaisoOasisPrices() {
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
  const dateOk = /^\d{4}-\d{2}-\d{2}$/.test(fetched) && fetched <= today()
  const ready = nodeOk && !!file && dateOk && !viewOnly && !busy

  const upload = async () => {
    if (!file || !ready) return
    setBusy(true); setRefusal(null); setLanded(null)
    try {
      const out = await marketPricesApi.uploadCaisoOasis(project, market, node.trim(), file, fetched)
      setLanded(out)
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
      <p className="text-muted">Download an LMP file from CAISO OASIS yourself (DAM: PRC_LMP, RTM:
        PRC_INTVL_LMP, CSV or its zip), then add it here. Nothing is fetched from CAISO.</p>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col">Market
          <select className={input} value={market} data-testid="caiso-market"
                  onChange={e => setMarket(e.target.value as CaisoMarket)}>
            <option value="DAM">DAM · day-ahead</option>
            <option value="RTM">RTM · real-time</option>
          </select>
        </label>
        <label className="flex flex-col">OASIS node
          <input className={input} value={node} spellCheck={false} maxLength={48}
                 aria-invalid={node !== '' && !nodeOk} data-testid="caiso-node"
                 onChange={e => setNode(e.target.value)} />
        </label>
        <label className="flex flex-col">Downloaded file (CSV or zip)
          <input type="file" accept=".csv,.zip,text/csv,application/zip" className={input}
                 data-testid="caiso-file" onChange={e => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <label className="flex flex-col">Download date
          <input type="date" className={input} value={fetched} max={today()} data-testid="caiso-date"
                 aria-invalid={!dateOk} onChange={e => setFetched(e.target.value)} />
        </label>
        <button type="button" className="underline disabled:opacity-40" data-testid="caiso-add"
                disabled={!ready} onClick={upload}>Add to the Library</button>
      </div>
      <p className="text-muted">{market === 'DAM'
        ? `DAM is stored as a ${SEMANTICS.DAM}.`
        : `RTM is stored as a ${SEMANTICS.RTM}.`}</p>
      {node !== '' && !nodeOk && (
        <p className="text-danger">Node: 1–48 letters, digits, "_", "-" or ".".</p>)}
      {blocked && <p className="text-muted" data-testid="caiso-blocked">{blocked}</p>}
      {busy && <p role="status">Reading the file…</p>}
      {refusal && <p role="alert" className="text-danger" data-testid="caiso-refusal">{refusal}</p>}
      {landed && (
        <p role="status" className="text-success" data-testid="caiso-landed">
          Stored as {landed.ref.id} v{landed.ref.version}: {landed.market} · {landed.node} · {landed.rows} prices
          {' '}from {landed.first} to {landed.last} · {landed.resolution} · downloaded {landed.fetched}
          {' '}· {SEMANTICS[landed.market]}
        </p>
      )}
    </fieldset>
  )
}
