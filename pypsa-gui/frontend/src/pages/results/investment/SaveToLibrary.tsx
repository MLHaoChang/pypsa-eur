// "Save to Library" for a contract / PPA or a connection agreement (SCU 05, L1),
// a secondary button with a name field as in the tariff builder. The item is the form's current values, the
// project's pin (`library_ref`) left out; the server judges it against the kind's
// schema and a refusal is shown in its words. Saving an existing name makes a
// new version; the Library is the organisation's, so every project in it can pick it.
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { libraryApi, type LibraryItemKind } from '../../../api/commercial'
import { formatApiDetail } from '../../../api/client'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { CONTRACT_FIELDS, PLACEHOLDER_MARK, contractType } from './contractModel'
import { boundsHint } from '../../hubDesign/cards/LoadSettingsForm'
import { nameProblem, priorVersion, refusalWords, savedWords, type FieldWords } from './libraryWords'

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'
// The contract's own `id` stays: the item schema requires it, and a pick renumbers it (startingPoint).
// The project's pin and its own assets and loads do not travel: another project's
// assets are never silently bound, so they become the fill-in marker the pick asks to replace.
// The connection agreement editor's own words for its fields (ConnectionEditor); a field it does not show has none.
const CONNECTION_WORDS: Record<string, string> = {
  kind: 'connection kind', import_cap_mw: 'import cap', export_cap_mw: 'export cap', envelope: 'envelope series',
  curtailment_hours_per_year: 'curtailment hours a year',
  curtailment_compensation_eur_per_mwh: 'curtailment compensation',
}
const MARKERS: Record<string, string> = { asset_ids: 'asset', load_ids: 'load' }
export function libraryPayload(item: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(item)) {
    if (k === 'library_ref') continue
    out[k] = k in MARKERS && Array.isArray(v) && v.length > 0 ? [`${PLACEHOLDER_MARK}${MARKERS[k]}`] : v
  }
  return out
}

function words(e: unknown): string {
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (d != null) return formatApiDetail(d)
  return e instanceof Error ? e.message : 'the request failed'
}

/** The item's meta: an untouched illustrative value keeps its label in the Library (GK B 101), so the
 *  picked copy shows it until the value is changed or confirmed. Prices are named in the notes. */
export function libraryMeta(illustrative: readonly string[]): Record<string, unknown> {
  if (illustrative.length === 0) return {}
  return {
    source: 'illustrative',
    description: 'Contains illustrative default values, not market data: replace or confirm them.',
    notes: ['illustrative:true', `untouched illustrative values: ${illustrative.join(', ')}`],
  }
}

export function SaveToLibrary({ kind, what, item, suggest, illustrative = [] }: {
  kind: Extract<LibraryItemKind, 'contract' | 'connection_agreement'>
  what: string                       // "PPA ppa1", "the connection agreement"
  item: Record<string, unknown>
  suggest: string
  /** Price fields still equal to the illustrative Library default they were copied from. */
  illustrative?: readonly string[]
}) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [name, setName] = useState(suggest)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const save = async () => {
    setBusy(true); setMsg(null)
    const title = name.trim()
    const bad = nameProblem(title)
    if (bad) { setMsg({ tone: 'error', text: `Not saved to the Library: ${bad}` }); setBusy(false); return }
    try {
      const prior = await priorVersion(kind, title)
      const ref = await libraryApi.putItem(kind, title, libraryPayload(item), libraryMeta(illustrative))
      setMsg({ tone: 'ok', text: savedWords(title, ref, prior) })
      await qc.invalidateQueries({ queryKey: nk(project, 'library') })
    } catch (e) {
      const type = kind === 'contract' ? contractType(item as never) : null
      const fieldWords = (key: string): FieldWords | null => {
        if (kind === 'connection_agreement') {
          const label = CONNECTION_WORDS[key]
          return label ? { label } : null
        }
        const spec = type ? CONTRACT_FIELDS[type].find(f => f.key === key) : undefined
        return spec ? { label: spec.label, hint: spec.bounds ? boundsHint(spec.bounds) : undefined } : null
      }
      const raw = words(e)
      setMsg({ tone: 'error', text: refusalWords(raw, what, fieldWords) })
    } finally { setBusy(false) }
  }
  return (
    <div className="space-y-1" data-testid={`save-lib-${kind}`}>
      <div className="flex flex-wrap items-center gap-2">
        <label>Library name{' '}
          <input aria-label={`Library name for ${what}`} className={`${input} w-32`} value={name}
                 onChange={e => setName(e.target.value)} /></label>
        <button type="button" className="px-2 py-1 rounded border border-border"
                disabled={busy || !name.trim()} aria-label={`Save ${what} to the Library`}
                onClick={() => { void save() }}>Save to Library</button>
      </div>
      {msg && <p role={msg.tone === 'error' ? 'alert' : 'status'}
                 className={msg.tone === 'error' ? 'text-danger' : 'text-success'}>{msg.text}</p>}
    </div>
  )
}
