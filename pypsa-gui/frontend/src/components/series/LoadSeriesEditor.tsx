// The load series editor (TS-01): an archetype with its scale, or a measured
// upload, previewed with its numbers before Apply; then optional refinement
// (TS-04). One component, host-agnostic: the load's Properties panel (Expert)
// and the Time Series drawer (Guided and Expert) mount the same thing, and
// the section-4 load row will (UX review 2026-10-20).
//
// Guided shows the key parameters — archetype or preset, peak or annual
// energy, the preview, Apply. The archetype's own parameters and the
// refinement ops sit under Advanced, open by default in Expert.
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, Upload } from 'lucide-react'
import { Btn, Seg } from '../PageKit'
import { archetypeLabel, paramLabel } from '../../plainNames'
import { seriesApi, type PendingSeries } from '../../api/profiles'
import { resultsApi } from '../../api/simulation'
import { siteSceneApi } from '../../api/siteScene'
import { networkApi } from '../../api/network'
import { campusApi, errorText } from '../../api/campusElectrical'
import { criticalBusMoved } from '../../pages/hubDesign/dcCardWords'
import {
  CurrentSeriesLine, DisabledReason, INPUT, PendingCard, RefinePanel, GenerateError, ReplayToggle, useReplay,
  type EditorMode,
} from './SeriesKit'

const SCALE_KEYS = new Set(['peak_mw', 'annual_mwh', 'preset'])
const UNITS = ['kW', 'MW', 'kWh', 'MWh']

export interface LoadSeriesEditorProps {
  project: string
  component: string
  mode: EditorMode
  /** Start on the upload tab (the Time Series row's upload button). */
  initialTab?: 'archetype' | 'upload'
}

function coerce(raw: string, like: unknown): unknown {
  if (raw === '') return like
  if (typeof like === 'number') return Number(raw)
  if (typeof like === 'boolean') return raw === 'true'
  if (Array.isArray(like)) {
    // A plain list, "2025-12-25, 2025-12-26" or "31, 32"; JSON still works.
    if (raw.trim().startsWith('[')) {
      try { return JSON.parse(raw) } catch { return raw }
    }
    return raw.split(',').map(x => x.trim()).filter(Boolean)
      .map(x => (Number.isNaN(Number(x)) ? x : Number(x)))
  }
  if (like === null) {
    try { return JSON.parse(raw) } catch { return raw }
  }
  return raw
}

// The loads a data-centre project's set-up owns (backend DC_SPLIT_LOADS).
const DC_OWNED_LOADS = ['it_load', 'cooling']

interface AmbientBasis {
  source: 'default' | 'site_location' | 'entered'; entered?: string[]; mean_c: number
  design_day_peak_c: number; peak_pue: number; peak_facility_mw: number
}
const AMBIENT_SOURCE_TEXT = {
  site_location: 'from the site location. It is a climate zone, not weather data',
  default: 'from the default temperate curve. No site location was set',
  entered: 'as entered',
} as const
const ENTERED_NAME: Record<string, string> = {
  ambient_annual_mean_c: 'mean', ambient_seasonal_amplitude_k: 'seasonal swing',
  ambient_diurnal_amplitude_k: 'daily swing',
}

function ambientBasisText(a: AmbientBasis): string {
  // An unknown engine key is dropped, not printed.
  const names = (a.entered ?? []).map(k => ENTERED_NAME[k]).filter((n): n is string => !!n)
  const entered = (a.entered ?? []).length > 0
  const source = a.source !== 'entered' && entered
    ? `${names.length ? `your entries (${names.join(', ')})` : 'your entries'}, the rest ${AMBIENT_SOURCE_TEXT[a.source]}`
    : AMBIENT_SOURCE_TEXT[a.source]
  return `Ambient temperature: ${source}. Mean ${a.mean_c.toFixed(1)} °C · design-day peak ${a.design_day_peak_c.toFixed(1)} °C · peak PUE ${a.peak_pue.toFixed(2)} · peak facility load ${a.peak_facility_mw.toFixed(1)} MW`
}

export default function LoadSeriesEditor({ project, component, mode, initialTab = 'archetype' }: LoadSeriesEditorProps) {
  const [tab, setTab] = useState<'archetype' | 'upload'>(initialTab)
  const [choice, setChoice] = useState('industrial')
  const [scaleKind, setScaleKind] = useState<'peak' | 'energy'>('peak')
  const [scale, setScale] = useState('')
  const [overrides, setOverrides] = useState<Record<string, string>>({})
  const [advanced, setAdvanced] = useState(mode === 'expert')
  const [pending, setPending] = useState<PendingSeries | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [unit, setUnit] = useState('kW')
  const [timezone, setTimezone] = useState('')
  const [annual, setAnnual] = useState('')

  const { data: catalogue } = useQuery({ queryKey: ['load-archetypes'], queryFn: seriesApi.loadArchetypes })
  const preset = catalogue?.presets.find(p => p.name === choice)
  const archetypeName = preset ? preset.archetype : choice
  const defaults = useMemo(
    () => catalogue?.archetypes.find(a => a.name === archetypeName)?.params ?? {},
    [catalogue, archetypeName],
  )

  // The editor opens on what the load carries: its shape (when it is one of
  // the archetypes), its peak and its bus's unit. Generating is an explicit
  // replace, so the peak is shown as a hint and the field stays empty.
  const { data: current } = useQuery({
    queryKey: ['series-current', project, 'loads', 'p_set', component],
    queryFn: () => seriesApi.current(project, 'loads', 'p_set', component),
  })
  const [seeded, setSeeded] = useState(false)
  const currentKind = current?.exists ? current.kind : null
  if (!seeded && catalogue && current) {
    setSeeded(true)
    const known = [...catalogue.archetypes, ...catalogue.presets].some(a => a.name === currentKind)
    if (known && currentKind) setChoice(currentKind)
  }
  const peakUnit = current?.unit || 'MW'
  const energyUnit = current?.energy_unit || 'MWh'
  const peakLabel = `Peak load (${peakUnit})`
  const energyLabel = `Annual energy (${energyUnit})`
  const replay = useReplay(project, 'loads', 'p_set', component, archetypeName)
  const generate = useMutation({
    mutationFn: (replayRefinements: boolean) => {
      const params: Record<string, unknown> = {}
      for (const [k, v] of Object.entries(overrides)) params[k] = coerce(v, defaults[k])
      params[scaleKind === 'peak' ? 'peak_mw' : 'annual_mwh'] = Number(scale)
      if (preset) params.preset = preset.name
      return seriesApi.generateLoad(project, {
        archetype: archetypeName, loads: [component], params, ...(replayRefinements ? {} : { replay_refinements: false }),
      })
    },
    onSuccess: setPending,
  })
  const upload = useMutation({
    mutationFn: () => seriesApi.uploadLoad(project, file as File, {
      unit, timezone: timezone || undefined, annual_mwh: annual ? Number(annual) : undefined,
    }),
    onSuccess: setPending,
  })

  // A load the data-centre set-up owns takes no profile of its own: say so
  // before any work, with the set-up's numbers, instead of building a preview
  // the server then refuses.
  const { data: eh } = useQuery({
    queryKey: ['eh-template', project], queryFn: () => resultsApi.getEhTemplate(project, { quiet: true }),
    staleTime: 60_000,
  })
  const dcBlock = (eh as { dc_load?: { spec?: { pue_at_design?: number; site_latitude?: number | null; phases?: { it_mw?: number }[] }; ambient?: AmbientBasis } } | null)
    ?.dc_load
  const dcSpec = dcBlock?.spec
  const qc = useQueryClient()
  // The ambient is fixed at create (04b): the card offers a re-derive from the
  // site anchor's latitude once it differs from the one the ambient came from.
  const { data: anchorDoc } = useQuery({
    queryKey: ['site-anchor', project], queryFn: () => siteSceneApi.getAnchor(project),
    enabled: !!dcBlock?.ambient && DC_OWNED_LOADS.includes(component), staleTime: 30_000,
  })
  const anchorLat = anchorDoc?.anchor?.lat ?? null
  // Compare the rounded values the card prints, so two latitudes that read the
  // same never offer a re-derive.
  const round2 = (x: number) => Math.round(x * 100) / 100
  const storedLat = dcSpec?.site_latitude ?? null
  const siteMoved = dcBlock?.ambient != null && dcBlock.ambient.source !== 'entered' && anchorLat != null
    && (storedLat == null || round2(anchorLat) !== round2(storedLat))
  const rederive = useMutation({
    mutationFn: (lat: number) => campusApi.setDcLoad(project, { site_latitude: lat }),
    onSuccess: () => refresh(),
  })
  const undo = useMutation({ mutationFn: () => networkApi.undo(), onSuccess: () => { rederive.reset(); refresh() } })
  // The "re-derived" notice lasts while the site is where it was re-derived for.
  const rederiveShown = rederive.isSuccess && anchorLat != null && rederive.variables != null
    && round2(rederive.variables) === round2(anchorLat)
  function refresh() {
    for (const queryKey of [['eh-template', project], ['series-current', project], ['loads']]) void qc.invalidateQueries({ queryKey })
  }
  if (dcSpec && DC_OWNED_LOADS.includes(component)) {
    const it = dcSpec.phases?.map(p => p.it_mw).filter((v): v is number => typeof v === 'number').pop()
    const detail = [it != null ? `IT ${it} MW` : null, dcSpec.pue_at_design != null ? `PUE ${dcSpec.pue_at_design}` : null]
      .filter(Boolean).join(', ')
    return (
      <div className="text-xs" data-testid="load-series-editor">
        <p className="text-muted" data-testid="dc-owned-note">
          This load follows the data-centre set-up{detail ? ` (${detail})` : ''}. Change the IT load, PUE and critical share in the
          Data centre card; a profile cannot replace this load.
        </p>
        {dcBlock?.ambient && <p className="mt-1 text-muted" data-testid="dc-ambient-basis">{ambientBasisText(dcBlock.ambient)}</p>}
        {dcBlock?.ambient && (
          <div className="mt-1 text-muted" data-testid="dc-ambient-fixed">
            <p>
              The ambient was fixed when the project was created. Moving the site does not change it.
              {siteMoved
                ? ` The site is now at latitude ${anchorLat.toFixed(2)}°${storedLat != null ? `. The ambient came from ${storedLat.toFixed(2)}°` : ''}.`
                : ''}
            </p>
            {siteMoved && (
              <>
                <button type="button" className="text-link underline underline-offset-2 disabled:opacity-50"
                  disabled={rederive.isPending} onClick={() => rederive.mutate(anchorLat)}>
                  {rederive.isPending ? 'Re-deriving…' : 'Re-derive from the site location'}
                </button>
                <span className="ml-2">Rebuilds the facility load. Undo restores it. Fields you entered stay.</span>
              </>
            )}
            {rederiveShown && (
              <p role="status" data-testid="dc-ambient-rederived">
                The ambient and the facility load were re-derived from the site location.{' '}
                {rederive.data?.critical_bus ? `${criticalBusMoved(rederive.data.critical_bus)} ` : ''}
                <button type="button" className="text-link underline underline-offset-2 disabled:opacity-50"
                  disabled={undo.isPending} onClick={() => undo.mutate()}>
                  {undo.isPending ? 'Undoing…' : 'Undo'}
                </button>
              </p>
            )}
            {rederive.isError && <p role="alert" className="text-danger">{errorText(rederive.error)}</p>}
            {undo.isError && <p role="alert" className="text-danger">{errorText(undo.error)}</p>}
          </div>
        )}
      </div>
    )
  }

  const busy = generate.isPending || upload.isPending
  const error = generate.error ?? upload.error

  return (
    <div className="text-xs" data-testid="load-series-editor">
      <CurrentSeriesLine project={project} componentType="loads" attribute="p_set" component={component}
        onPending={p => { setPending(p); setAdvanced(true) }} />
      <Seg value={tab} onChange={v => { setTab(v); setPending(null) }}
        options={[{ value: 'archetype', label: 'Archetype' }, { value: 'upload', label: 'Measured upload' }]} />

      {tab === 'archetype' ? (
        <div className="mt-2 space-y-1">
          <label className="flex items-center gap-2">
            <span className="w-20 text-muted">Shape</span>
            <select aria-label="Archetype" className={INPUT} value={choice} onChange={e => { setChoice(e.target.value); setOverrides({}) }}>
              <optgroup label="Archetypes">
                {(catalogue?.archetypes ?? []).map(a => <option key={a.name} value={a.name}>{archetypeLabel(a.name)}</option>)}
              </optgroup>
              <optgroup label="Presets">
                {(catalogue?.presets ?? []).map(p => <option key={p.name} value={p.name}>{archetypeLabel(p.name)}</option>)}
              </optgroup>
            </select>
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-20 text-muted">Scale</span>
            <Seg value={scaleKind} onChange={setScaleKind}
              options={[{ value: 'peak', label: <span className="whitespace-nowrap">{peakLabel}</span> },
                { value: 'energy', label: <span className="whitespace-nowrap">{energyLabel}</span> }]} />
            <input aria-label={scaleKind === 'peak' ? peakLabel : energyLabel} className={`${INPUT} w-24`}
              placeholder={scaleKind === 'peak' && current?.peak != null ? `now ${Number(current.peak.toFixed(2))}` : ''}
              inputMode="decimal" value={scale} onChange={e => setScale(e.target.value)} />
          </div>
          <button type="button" className="block text-[11px] text-accent" onClick={() => setAdvanced(!advanced)}>
            {advanced ? 'Hide advanced' : 'Advanced'}
          </button>
          {advanced && (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-1" data-testid="archetype-params">
              {Object.entries(defaults).filter(([k]) => !SCALE_KEYS.has(k)).map(([k, v]) => (
                <label key={k} className="flex items-center gap-1">
                  <span className="text-muted flex-1 min-w-0 break-words">{paramLabel(k)}</span>
                  {typeof v === 'boolean' ? (
                    <input aria-label={paramLabel(k)} type="checkbox"
                      checked={overrides[k] !== undefined ? overrides[k] === 'true' : v}
                      onChange={e => setOverrides({ ...overrides, [k]: String(e.target.checked) })} />
                  ) : (
                    <input aria-label={paramLabel(k)} className={`${INPUT} w-24`}
                      placeholder={Array.isArray(v) ? (v.length ? v.join(', ') : 'none, comma-separated')
                        : v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v)}
                      value={overrides[k] ?? ''} onChange={e => setOverrides({ ...overrides, [k]: e.target.value })} />
                  )}
                </label>
              ))}
            </div>
          )}
          <div className="flex items-center gap-2">
            <Btn variant="primary" onClick={() => generate.mutate(replay.replay)} disabled={!scale || busy}>
              <Play size={12} /> Preview
            </Btn>
            <ReplayToggle {...replay} />
            <DisabledReason reason={scale ? null
              : `Enter ${scaleKind === 'peak' ? `a peak in ${peakUnit}` : `the annual energy in ${energyUnit}`} to preview.`} />
          </div>
        </div>
      ) : (
        <div className="mt-2 space-y-1">
          <input aria-label="Meter file" type="file" accept=".csv,.xlsx,.xls"
            onChange={e => setFile(e.target.files?.[0] ?? null)} />
          <label className="flex items-center gap-2">
            <span className="w-20 text-muted">Unit</span>
            <select aria-label="Unit" className={INPUT} value={unit} onChange={e => setUnit(e.target.value)}>
              {UNITS.map(u => <option key={u}>{u}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2">
            <span className="w-20 text-muted">Time zone</span>
            <input aria-label="Time zone" className={`${INPUT} w-40`} placeholder="project's, else UTC"
              value={timezone} onChange={e => setTimezone(e.target.value)} />
          </label>
          <label className="flex items-center gap-2">
            <span className="w-20 text-muted">Rescale</span>
            <input aria-label="Rescale to annual MWh" className={`${INPUT} w-24`} placeholder="MWh, optional"
              value={annual} onChange={e => setAnnual(e.target.value)} />
          </label>
          <div className="flex items-center gap-2">
            <Btn variant="primary" onClick={() => upload.mutate()} disabled={!file || busy}>
              <Upload size={12} /> Read file
            </Btn>
            <DisabledReason reason={file ? null : 'Choose a meter file to read.'} />
          </div>
        </div>
      )}

      <GenerateError error={error} onRetryWithoutOps={() => generate.mutate(false)} />

      {pending && (
        <>
          {pending.unmatched?.length ? (
            <p className="text-[11px] text-muted mt-1">Not loads here: {pending.unmatched.join(', ')}</p>
          ) : null}
          <PendingCard project={project} component={component} pending={pending} power attribute="p_set" />
          {advanced && <RefinePanel project={project} pending={pending} power onRefined={setPending} />}
        </>
      )}
    </div>
  )
}
