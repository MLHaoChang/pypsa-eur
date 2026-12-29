// DC study chain 22 PR B: the "Cover the loss of a unit" sub-block of Solver
// settings › Network › Reliability (Expert only; Guided has no home for a
// dispatch setting, UX 41). It edits the three solver-config fields PR A added:
// the switch, the losses to cover and the response time.
//
// Every label is the catalogue's plain name (`plainNameOf('reliability', …)`),
// so this block, the catalogue and the Results card name the setting one way.
// "Losses to cover" is a picker over the project's own units, batteries and
// grid-import links, never free text; empty means the engine's automatic list.
// While the switch is off the two fields stay visible, disabled, with the
// reason in words. A response time that is not a number above 0 is refused
// inline, opening with the field's label, and never patched into the draft.
import { useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import type { SolverConfig } from '../../api/types'
import { networkApi } from '../../api/network'
import { scucApi } from '../../api/scuc'
import { plainNameOf } from '../../catalogue/displayPlainNames'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'

export const SCUC_WORDS = {
  title: plainNameOf('reliability', 'scuc') ?? 'Cover the loss of a unit',
  losses: plainNameOf('reliability', 'scuc_contingencies') ?? 'Losses to cover',
  response: plainNameOf('reliability', 'scuc_response_min') ?? 'Response time',
}
export const DEFAULT_RESPONSE_MIN = 10
/** Pickable losses shown before "(N more) Show all" folds the rest. */
export const SHOWN_AT_FIRST = 8
/** The engine's automatic list (`scuc.auto_contingencies`): every on/off unit, battery and grid import. */
export const NONE_PICKED =
  'None picked: every unit with on/off decisions, every battery and every grid import are covered, one at a time. A plant or battery behind a grid import covers nothing: it counts as part of that import.'
export const SOME_PICKED = 'Only the losses picked here are covered.'
export const OFF_REASON = `Turn on ${SCUC_WORDS.title} to set these.`
export const RESPONSE_REFUSAL = `${SCUC_WORDS.response}: enter a number of minutes above 0.`

/** One pickable loss: the same kind nouns as the Results card. */
export interface LossOption { kind: 'Unit' | 'Battery' | 'Storage' | 'Grid link'; name: string }

/** The pickable losses, or null until all three lists have loaded (so no name reads "not in this network" early). */
function useLossOptions(): LossOption[] | null {
  const project = useUIStore(s => s.currentProject)
  const opts = { staleTime: 30_000 }
  const { data: gens } = useQuery({ queryKey: nk(project, 'generators'), queryFn: networkApi.getGenerators, ...opts })
  const { data: stores } = useQuery({ queryKey: nk(project, 'storage_units'), queryFn: networkApi.getStorageUnits, ...opts })
  const { data: links } = useQuery({ queryKey: nk(project, 'links', 'scuc'), queryFn: scucApi.links, ...opts })
  if (!gens || !stores || !links) return null
  return [
    ...gens.map(g => ({ kind: 'Unit' as const, name: g.name })),
    ...stores.map(s => ({ kind: links.storage.includes(s.name) ? 'Storage' as const : 'Battery' as const, name: s.name })),
    ...links.links,
  ]
}

export function ScucSettings({ draft, patch, onError }: {
  draft: SolverConfig
  patch: (p: Partial<SolverConfig>) => void
  /** The block's refusal sentence, or null; the page disables Save while it is set. */
  onError?: (error: string | null) => void
}) {
  const loaded = useLossOptions()
  const options = loaded ?? []
  const on = !!draft.scuc
  const picked = draft.scuc_contingencies ?? []
  const known = new Set(options.map(o => o.name))
  const gone = loaded ? picked.filter(n => !known.has(n)) : []
  const [responseText, setResponseText] = useState<string | null>(null)
  const [allShown, setAllShown] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)
  const lastError = useRef<string | null>(null)
  const report = (e: string | null) => {
    setRefusal(e)
    if (lastError.current !== e) { lastError.current = e; onError?.(e) }
  }
  const toggle = (name: string, checked: boolean) => patch({
    scuc_contingencies: checked ? [...picked, name] : picked.filter(n => n !== name),
  })
  const shownResponse = responseText ?? String(draft.scuc_response_min ?? DEFAULT_RESPONSE_MIN)
  return (
    <div id="solver-scuc" data-testid="solver-scuc" className="mt-3 pt-3 border-t border-border flex flex-col gap-2">
      <label className="flex items-center gap-2 text-xs text-text">
        <input type="checkbox" data-testid="solver-scuc-on" checked={on}
          onChange={e => {
            if (!e.target.checked) { setResponseText(null); report(null) }  // off: nothing to refuse
            patch({ scuc: e.target.checked })
          }} />
        {SCUC_WORDS.title}
      </label>
      <p className="text-[10px] text-muted">
        Keep enough response online that the rest of the fleet covers the loss of any one of the Losses to
        cover within the response time. The run commits more units, so it costs more.
        It can also take several times as long, most of all for a full
        year and with many units of different sizes. Picking fewer
        losses makes it faster.
      </p>
      <fieldset disabled={!on} className="flex flex-col gap-1 disabled:opacity-60" data-testid="solver-scuc-losses">
        <legend className="text-[10px] text-muted">{SCUC_WORDS.losses}</legend>
        {loaded && options.length === 0 && gone.length === 0 ? (
          <p className="text-[10px] text-muted">This network has no unit, battery or grid link yet.</p>
        ) : (
          <div className="flex flex-col gap-0.5 border border-border rounded px-2 py-1">
            {(allShown ? options : options.slice(0, SHOWN_AT_FIRST)).map(o => (
              <label key={`${o.kind}:${o.name}`} className="flex items-center gap-2 text-[11px]">
                <input type="checkbox" checked={picked.includes(o.name)}
                  onChange={e => toggle(o.name, e.target.checked)} />
                <span className="text-muted">{o.kind}</span> <span className="text-text">{o.name}</span>
              </label>
            ))}
            {gone.map(n => (
              <label key={`gone:${n}`} className="flex items-center gap-2 text-[11px]" data-testid="solver-scuc-gone">
                <input type="checkbox" checked onChange={() => toggle(n, false)} />
                <span className="text-text">{n}</span>
                <span className="text-warn">Not in this network: untick it to run.</span>
              </label>
            ))}
            {options.length > SHOWN_AT_FIRST && (
              <button type="button" data-testid="solver-scuc-more" aria-expanded={allShown}
                onClick={() => setAllShown(a => !a)}
                className="self-start text-[11px] text-muted underline underline-offset-2">
                {allShown ? '▾ Show fewer' : `▸ (${options.length - SHOWN_AT_FIRST} more) Show all`}
              </button>
            )}
          </div>
        )}
        {on && picked.length === 0 && (
          <p className="text-[10px] text-muted" data-testid="solver-scuc-none-picked">{NONE_PICKED}</p>
        )}
        {on && picked.length > 0 && (
          <p className="text-[10px] text-muted" data-testid="solver-scuc-some-picked">{SOME_PICKED}</p>
        )}
      </fieldset>
      <label className="flex flex-col gap-1">
        <span className="text-[10px] text-muted">{SCUC_WORDS.response} (min)</span>
        <input type="number" data-testid="solver-scuc-response" disabled={!on} min={0} step={1}
          value={shownResponse} aria-invalid={refusal ? true : undefined}
          onChange={e => {
            setResponseText(e.target.value)
            const v = parseFloat(e.target.value)
            if (!Number.isFinite(v) || v <= 0) { report(RESPONSE_REFUSAL); return }
            report(null)
            patch({ scuc_response_min: v })
          }}
          className="w-28 px-2 py-1 border border-border rounded text-xs font-mono bg-bg focus:outline-none focus:border-accent disabled:opacity-60"
        />
      </label>
      {!on && <p className="text-[10px] text-muted" data-testid="solver-scuc-off-reason">{OFF_REASON}</p>}
      {refusal && on && <p className="text-[10px] text-danger" role="alert" data-testid="solver-scuc-response-error">{refusal}</p>}
    </div>
  )
}
