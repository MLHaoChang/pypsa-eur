// The connection's energization, ramp limit, oscillation band and fault-level
// source, in Connection & grid (design §5: they belong to section 3). This is
// the one editor for the three limits you can set (DC 03 slice 6): a value with
// its unit, where it comes from (only "assumed" leaves it to check), a note,
// Save per line, and a reset that names what it resets to. The rows say where
// each value is set. Energization stays read-only here; its schedule is edited
// on the connection link. The fault level's value lives here too (one editor,
// written to the PoC bus's `eh_sk_mva`); Properties and the site form show it
// read-only and route here. Guided and Expert get the same control: here in
// Expert, and in Guided the field drawer a to-check item opens (App.tsx).
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PageSection } from '../PageKit'
import type { FlowEnergization, FlowTarget } from '../../api/flow'
import {
  campusApi, type GridLimitItem, type GridLimitSetting, type GridLimitSource, type GridReadinessRow,
} from '../../api/campusElectrical'
import { networkApi } from '../../api/network'
import type { Link } from '../../api/types'
import { assetSchemaApi } from '../../api/assetSchema'
import { useConnectionLimit, useEnergization, useHubTemplate, useImportLinks } from '../../pages/hubDesign/useHubData'
import { displayName } from '../../utils/displayName'
import { updateAsset } from '../../utils/assetWrite'
import { useUIStore } from '../../store/uiStore'
import { openFlowTarget, openFlowTargetInPlace } from '../../layout/flowNavigation'
import { blockerMessage } from '../../utils/blockerMessage'
import { nk } from '../../utils/queryKeys'
import { useFlowScope } from '../flowScope/useFlowScope'
import { fmt, useGridReadiness } from './GridReadinessScorecard'
import BackgroundHarmonicsRow from './BackgroundHarmonicsRow'
import ContingencyListRow from './ContingencyListRow'
import { ENERGIZED_SENTENCE, EnergizationRows } from './EnergizationRows'

const SHOWN: Record<string, string> = {
  energization_peak: 'Energization',
  ramp_rate: 'Connection ramp limit',
  oscillation: 'Oscillation band',
  scr: 'Fault level at the connection point',
}

/** The three limits the user can set: row kind → unit the value is entered in and its valid range. */
const EDITABLE: Record<string, { unit: string; max: number | null; hint: string }> = {
  ramp_rate: { unit: 'MW/min', max: null, hint: 'above 0' },
  oscillation: { unit: '% of connection, peak-to-peak', max: 100, hint: 'above 0, at most 100' },
  scr: { unit: 'MVA', max: null, hint: '' },
}

const SOURCES: { id: GridLimitSource; label: string }[] = [
  { id: 'code', label: 'Grid code' },
  { id: 'datasheet', label: 'Datasheet' },
  { id: 'measured', label: 'Measured' },
  { id: 'assumed', label: 'Assumed (to check)' },
]
const SOURCE_WORDS: Record<string, string> = { code: 'grid code', datasheet: 'datasheet', measured: 'measured', assumed: 'assumed' }

/** The row's kind: staged projects have one energization row per period, `energization_peak:2035`. */
const kindOf = (r: { id: string }) => r.id.split(':')[0]

const valueOf = (s: GridLimitSetting) => (s.user ?? s.default).value
const sourceOf = (s: GridLimitSetting): GridLimitSource => {
  const src = (s.user ?? s.default).source
  return (SOURCES.some(o => o.id === src) ? src : 'assumed') as GridLimitSource
}

/** What a reset returns to, in words: the template's value and source, the PQ profile's ramp (DC40C-RAMP (a):
 * one MW/min for every connection), or the generic placeholder. */
export function resetTarget(s: GridLimitSetting, unit: string, templateName?: string): string {
  const d = s.default
  const v = d.value != null ? `${Number(d.value.toPrecision(4))}${unit ? ` ${unit}` : ''}` : null
  const src = SOURCE_WORDS[d.source] ?? d.source
  if (d.origin === 'template') return `the ${templateName?.trim() || 'starting template'}'s ${v ? `${v}, ` : 'source '}${src}`
  if (d.origin === 'pq_profile') {
    const from = `the PQ profile${d.title ? ` “${d.title}”` : ''}: assumed, not scaled to this connection`
    return v ? `${v} from ${from}` : from
  }
  return `the generic placeholder${v ? ` ${v}` : ''}, assumed`
}

/** A PoC bus whose fault level this line edits, and its value. */
interface FaultBus { name: string; value: number | null }

function LimitEditor({ row, setting, label, faultBuses }: {
  row: GridReadinessRow; setting: GridLimitSetting; label: string; faultBuses?: FaultBus[]
}) {
  const project = useUIStore(s => s.currentProject) ?? ''
  const { registry } = useFlowScope()
  const qc = useQueryClient()
  const kind = kindOf(row)
  const { unit, max, hint } = EDITABLE[kind]
  const item: GridLimitItem = setting.item
  const withValue = item !== 'fault_level'
  const [value, setValue] = useState(valueOf(setting) != null ? String(valueOf(setting)) : '')
  const [source, setSource] = useState<GridLimitSource>(sourceOf(setting))
  const [note, setNote] = useState(setting.user?.note ?? '')
  const [error, setError] = useState<string | null>(null)
  const buses = faultBuses ?? []
  const [fault, setFault] = useState<Record<string, string>>(
    () => Object.fromEntries(buses.map(b => [b.name, b.value != null ? String(b.value) : ''])))
  // Per PoC bus: the entered value, whether it is valid, and whether it differs from what the bus holds.
  const faults = buses.map(b => {
    const text = fault[b.name] ?? ''
    const n = Number(text)
    return { bus: b, text, n,
      ok: text.trim() === '' ? b.value == null : Number.isFinite(n) && n > 0,
      changed: text.trim() !== '' && n !== b.value }
  })
  const faultOk = faults.every(f => f.ok)
  const faultChanged = faults.some(f => f.changed)
  const num = Number(value)
  const valueOk = faultOk && (!withValue || (value.trim() !== '' && Number.isFinite(num) && num > 0 && (max == null || num <= max)))
  const limitDirty = setting.user == null
    || source !== setting.user.source || note !== setting.user.note
    || (withValue && num !== setting.user.value)
  const dirty = limitDirty || faultChanged
  // Both reads move with a limit: the scorecard row and the project flow's to-check item.
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: ['campusElectrical', 'grid_readiness', project] }),
    qc.invalidateQueries({ queryKey: nk(project, 'flow') }),
  ])
  const save = useMutation({
    mutationFn: async () => {
      // The value goes through the ordinary bus update (the Properties path); the limit holds only its source and note.
      for (const f of faults) if (f.changed) await updateAsset(qc, project, 'buses', f.bus.name, { eh_sk_mva: f.n })
      if (limitDirty) await campusApi.setGridLimit(project, item, { ...(withValue ? { value: num } : {}), source, note })
    },
    onMutate: () => setError(null),
    onSuccess: refresh,
    onError: (e: unknown) => setError(blockerMessage(e)),
  })
  const reset = useMutation({
    mutationFn: () => campusApi.resetGridLimit(project, item),
    onMutate: () => setError(null),
    onSuccess: refresh,
    onError: (e: unknown) => setError(blockerMessage(e)),
  })
  const busy = save.isPending || reset.isPending
  const id = `limit-${item}`

  return (
    <div className="mt-1 flex flex-col gap-1" data-testid={`limit-editor-${item}`}>
      {withValue ? (
        <div className="flex items-center gap-1 text-[11px]">
          <input id={`${id}-value`} aria-label={`${label} value`} type="number" inputMode="decimal" min={0} step="any" value={value}
            aria-invalid={!valueOk} title={hint ? `${hint} ${unit}` : undefined}
            onChange={e => setValue(e.target.value)}
            className="w-24 rounded border border-border bg-bg px-1 py-0.5 tabular-nums" />
          <span className="text-muted">{unit}</span>
        </div>
      ) : (
        faults.length ? (
          <div className="flex flex-col gap-1">
            {faults.map(f => (
              <div key={f.bus.name} className="flex items-center gap-1 text-[11px]">
                <input aria-label={faults.length > 1 ? `${label} value, bus ${f.bus.name}` : `${label} value`}
                  type="number" inputMode="decimal" min={0} step="any" value={f.text}
                  aria-invalid={!f.ok} onChange={e => setFault(p => ({ ...p, [f.bus.name]: e.target.value }))}
                  className="w-24 rounded border border-border bg-bg px-1 py-0.5 tabular-nums" />
                <span className="text-muted">MVA, on the point-of-connection bus {f.bus.name}</span>
              </div>
            ))}
          </div>
        ) : (
          <span className="text-[11px] text-muted">Tag a bus as the point of connection to set its fault level.</span>
        )
      )}
      <div className="flex flex-wrap items-center gap-1 text-[11px]">
        <span className="text-muted">Source:</span>
        <select aria-label={`${label} source`} value={source}
          onChange={e => setSource(e.target.value as GridLimitSource)}
          className="rounded border border-border bg-bg px-1 py-0.5">
          {SOURCES.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
        </select>
        <input type="text" aria-label={`${label} note`} placeholder="Note (where it is from)" maxLength={500}
          value={note} onChange={e => setNote(e.target.value)}
          className="min-w-[10rem] flex-1 rounded border border-border bg-bg px-1 py-0.5" />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <button type="button" disabled={!valueOk || !dirty || busy} onClick={() => save.mutate()}
          className="rounded border border-border px-2 py-0.5 disabled:opacity-50">
          Save {label.replace(/^\w/, c => c.toLowerCase())}
        </button>
        {setting.user != null && (
          <button type="button" disabled={busy} onClick={() => reset.mutate()} className="underline">
            Reset to {resetTarget(setting, unit, registry?.preset_label)}
          </button>
        )}
      </div>
      {!valueOk && <p className="text-[11px] text-warn">
        {withValue ? `The value must be ${hint} ${unit}.` : 'The fault level must be above 0 MVA.'}</p>}
      {error && <p role="alert" className="text-[11px] text-warn" data-testid={`limit-error-${item}`}>{error}</p>}
    </div>
  )
}

export { useImportLinks }

/** A staged site: its energization schedule caps every period, so the one connection limit is not
 *  what binds; it is edited per period instead (template-e2e 02b, `EnergizationRows`). */
export function useStagedConnection(): boolean {
  const { template } = useHubTemplate()
  return (template?.energization ?? []).length > 0
}

/** A link's capacity unit: it follows the bus (t/h on a tonne bus), MW on an electric one. */
export function useCapacityUnit(link: string): string {
  const q = useQuery({ queryKey: ['assetUnits', 'Link', link], queryFn: () => assetSchemaApi.units('Link', link),
    staleTime: 60_000 })
  return q.data?.units?.p_nom || 'MW'
}

/** The connection limit's label: "Connection limit (MW)", and the link's plain name when there are several. */
export const connectionLimitLabel = (unit: string, link?: string) =>
  `Connection limit (${unit})${link ? `, ${displayName(link)}` : ''}`

/** The connection limit (template-e2e 02): an import link's capacity, written through the ordinary link
 *  update, so Expert's Properties shows the same number. One line per import link. A link with an
 *  energization schedule (`schedule`) is edited per period instead, beside its energization check. */
function ConnectionLimitLine({ link, named, staged, schedule, readiness, offGrid = false }: {
  link: Link; named: boolean; staged: boolean; schedule?: FlowEnergization; readiness: GridReadinessRow[]
  /** The tie carries no power (the server's off-grid note, template-e2e 51): its p_nom is a rating, not a limit. */
  offGrid?: boolean
}) {
  const project = useUIStore(s => s.currentProject) ?? ''
  const qc = useQueryClient()
  const unit = useCapacityUnit(link.name)
  const label = offGrid ? `Connection rating (${unit})${named ? `, ${displayName(link.name)}` : ''}`
    : connectionLimitLabel(unit, named ? link.name : undefined)
  const noun = offGrid ? 'Connection rating' : 'Connection limit'
  const [text, setText] = useState(String(link.p_nom))
  const [error, setError] = useState<string | null>(null)
  const n = Number(text)
  const ok = text.trim() !== '' && Number.isFinite(n) && n > 0
  const save = useMutation({
    mutationFn: () => updateAsset(qc, project, 'links', link.name, { p_nom: n }),
    onMutate: () => setError(null),
    // The readiness rows, the Site card's readiness and the flow's checks read the capacity too.
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: ['campusElectrical', 'grid_readiness', project] }),
      qc.invalidateQueries({ queryKey: nk(project, 'results', 'eh_readiness') }),
      qc.invalidateQueries({ queryKey: nk(project, 'flow') }),
    ]),
    onError: (e: unknown) => setError(`${noun}: ${blockerMessage(e)}`),
  })
  if (schedule) return <EnergizationRows entry={schedule} rating={link.p_nom} unit={unit} named={named} readiness={readiness} />
  return (
    <li data-testid="connection-limit-connection_limit" data-link={link.name} className="text-[12px]">
      <span className="font-semibold">{noun}{named ? ` · ${displayName(link.name)}` : ''}</span>
      {': '}<span className="tabular-nums">{`${Number(link.p_nom.toPrecision(6))} ${unit}`}</span>
      {staged ? (
        <span className="block text-muted" data-testid="connection-limit-staged">
          Set per period by the energization schedule, which caps each period.
        </span>
      ) : (
        <>
          <span className="block text-muted">{offGrid
            ? 'The connection\'s rating. This site draws nothing through it while it runs off the grid.'
            : 'The most the site can draw through this connection.'}</span>
          <div className="mt-1 flex flex-col gap-1" data-testid="limit-editor-connection_limit">
            <div className="flex items-center gap-1 text-[11px]">
              <input aria-label={label} type="number" inputMode="decimal" min={0} step="any" value={text}
                aria-invalid={!ok} onChange={e => setText(e.target.value)}
                className="w-24 rounded border border-border bg-bg px-1 py-0.5 tabular-nums" />
              <span className="text-muted">{unit}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <button type="button" disabled={!ok || n === link.p_nom || save.isPending} onClick={() => save.mutate()}
                className="rounded border border-border px-2 py-0.5 disabled:opacity-50">
                Save {noun.toLowerCase()}
              </button>
            </div>
            {!ok && <p className="text-[11px] text-warn">{noun}: must be above 0 {unit}.</p>}
            {error && <p role="alert" className="text-[11px] text-warn" data-testid="limit-error-connection_limit">{error}</p>}
          </div>
        </>
      )}
    </li>
  )
}

/** The point-of-connection buses and their fault levels; the readiness check takes the lowest. */
export function usePocFaultBuses(): FaultBus[] {
  const project = useUIStore(s => s.currentProject)
  const q = useQuery({ queryKey: nk(project, 'buses'), queryFn: networkApi.getBuses, enabled: !!project, staleTime: 30_000 })
  return (q.data ?? []).filter(b => b.eh_poc).map(b => {
    const v = Number(b.eh_sk_mva)
    return { name: b.name, value: Number.isFinite(v) && v > 0 ? v : null }
  })
}

/** `only` narrows the list to some row kinds: the Guided field drawer opens the one line a to-check item points at. */
export function ConnectionLimits({ only }: { only?: string[] } = {}) {
  const q = useGridReadiness()
  const faultBuses = usePocFaultBuses()
  const set = faultBuses.map(b => b.value).filter((v): v is number => v != null)
  const faultMva = set.length ? Math.min(...set) : null
  const expert = useUIStore(s => s.uiMode === 'expert')
  // Same button in both modes: Expert opens the Link's properties, Guided the field drawer over the card.
  const open = (t: FlowTarget) => (expert ? openFlowTarget(t) : openFlowTargetInPlace(t))
  const rows = (q.data?.rows ?? []).filter(r => kindOf(r) in SHOWN && (kindOf(r) !== 'scr' || r.setting) && (!only || only.includes(kindOf(r))))
  // One line per kind. Energization has one row per period: every period is listed,
  // so a connection that grows from 20 to 60 MW is never shown as 20 MW.
  const link = rows.find(r => kindOf(r) === 'ramp_rate')?.target as FlowTarget | undefined
  const importLinks = useImportLinks()
  const showLimit = importLinks.length > 0 && (!only || only.includes('connection_limit'))
  // A staged site's links with a schedule are edited per period, with the energization check beside
  // each row; the Energization line below would say it twice, so it gives way (UX 25, once per surface).
  const schedules = useEnergization()
  const scheduleOf = (name: string) => schedules.find(e => e.link === name)
  const perPeriod = showLimit && importLinks.some(l => scheduleOf(l.name))
  const kinds = Object.keys(SHOWN).filter(k => rows.some(r => kindOf(r) === k))
    .filter(k => !(perPeriod && k === 'energization_peak'))
  // Connection rows the scorecard left out (an off-grid island with its tie open): named with their reason,
  // never reported as "not tagged", since the connection is there.
  const excluded = (q.data?.excluded ?? []).filter(r => kindOf(r) in SHOWN && kindOf(r) !== 'scr')
  const staged = useStagedConnection()
  // The server's reason the network fixes no limit (`flow_service.import_capacity`): the same sentence
  // that blocks a weak-grid study, so Guided's drawer and Expert say the same thing (template-e2e 02).
  const limit = useConnectionLimit()
  const refusal = limit?.refusal
  // A tie that carries no power (template-e2e 51): said in te 18's words, not as a fault.
  const note = limit?.note
  return (
    <PageSection panelSection="connection_limits" title="Connection limits" hint="Set the ones you know">
      {refusal && (!only || only.includes('connection_limit')) && (
        <p role="alert" className="mb-2 text-[12px] text-warn" data-testid="connection-limit-refusal">{refusal}</p>
      )}
      {note && (!only || only.includes('connection_limit')) && (
        <p className="mb-2 text-[12px] text-muted" data-testid="connection-limit-note">{note}</p>
      )}
      {perPeriod && <p className="mb-2 text-[11px] text-muted" data-testid="energization-sentence">{ENERGIZED_SENTENCE}</p>}
      {showLimit && (
        <ul className="mb-3 flex flex-col gap-3">
          {/* Keyed on what is stored, so a save reloads the field. */}
          {importLinks.map(l => <ConnectionLimitLine key={`${l.name}:${l.p_nom}`} link={l}
            named={importLinks.length > 1} staged={staged} schedule={scheduleOf(l.name)} readiness={q.data?.rows ?? []}
            offGrid={Boolean(note)} />)}
        </ul>
      )}
      {only && kinds.length === 0 && showLimit ? null
        : q.isPending ? <p className="text-[12px] text-muted">Loading the connection limits…</p>
        : q.isError ? <p className="text-[12px] text-warn" data-testid="connection-limits-error">
            The connection limits could not be read.</p>
        : kinds.length === 0 && excluded.length > 0 ? (
            <div className="text-[12px] text-muted" data-testid="connection-limits-excluded">
              <p>These connection limits are left out of the scorecard for this project:</p>
              <ul className="mt-1 flex flex-col gap-1">
                {[...new Set(excluded.map(r => r.reason))].map(why => (
                  <li key={why}>
                    <span className="text-text">{excluded.filter(r => r.reason === why).map(r => r.requirement).join(', ')}</span>: {why}
                  </li>
                ))}
              </ul>
            </div>)
        : kinds.length === 0 ? (showLimit || only ? null
            : <p className="text-[12px] text-muted">No grid connection is tagged on this project.</p>)
          : (
            <ul className="flex flex-col gap-3" data-testid="connection-limits">
              {kinds.map(k => {
                const group = rows.filter(r => kindOf(r) === k)
                const lead = group[0]
                const staged = group.length > 1 || lead.id.includes(':')
                const editable = k in EDITABLE && lead.setting
                const figures = k === 'scr' ? (faultMva != null ? `${Number(faultMva.toPrecision(4))} MVA` : 'not set') : staged
                  ? group.map(r => `${r.id.split(':')[1] ?? ''} ${fmt(r.limit, r.unit)}`.trim()).join(' · ')
                  : fmt(lead.limit, lead.unit)
                return (
                  <li key={k} data-testid={`connection-limit-${k}`} className="text-[12px]">
                    <span className="font-semibold">{SHOWN[k]}</span>
                    {figures != null && <>{': '}<span className="tabular-nums">{figures}</span></>}
                    {group.some(r => r.assumed) && <span className="ml-1 text-muted">(assumed)</span>}
                    <span className="block text-muted">{lead.source}{lead.note && !staged ? `. ${lead.note}` : ''}</span>
                    {editable
                      // Keyed on what is stored, so a saved or reset limit reloads the fields.
                      ? (<>
                          <LimitEditor key={`${JSON.stringify(lead.setting)}:${JSON.stringify(faultBuses)}`} row={lead}
                            setting={lead.setting!} label={SHOWN[k]} faultBuses={k === 'scr' ? faultBuses : undefined} />
                          {!only && k === 'ramp_rate' && link && (
                            <span className="block text-[11px] text-muted">
                              Checked by Grid readiness; the optimisation's ramp is set on the connection link{' '}
                              <button type="button" className="underline" onClick={() => open(link)}>Edit the link ›</button>
                            </span>
                          )}
                        </>)
                      : k === 'energization_peak' && lead.target.field && (
                        <button type="button" className="underline text-[11px]" onClick={() => open(lead.target as FlowTarget)}>
                          Edit the energization schedule
                        </button>
                      )}
                  </li>
                )
              })}
            </ul>
          )}
      {(!only || only.includes('background_harmonics')) && <ul className="mt-3 flex flex-col gap-3"><BackgroundHarmonicsRow /></ul>}
      {(!only || only.includes('contingency_list')) && <ul className="mt-3 flex flex-col gap-3"><ContingencyListRow /></ul>}
    </PageSection>
  )
}
