// The island study, in the campus electrical panel (campus island plan, I9a).
//
// It edits the project's island sidecar (`island_config.json`) and shows the
// island report. Thin like the rest of the panel:
// - the form edits a few requirements in place (scenarios, the ride-through
//   numbers, N+k, linearised UC); each unit's control mode is shown read-only
//   with a link to its asset form, where the Controls block edits it
//   (control-strategy 02, design DC-04);
// - once a sidecar exists, the JSON editor holds its requirements only and
//   Save sends a PATCH of the values that changed, as plain values: the
//   server sets each source (GK B3 K4, K19). A project without one pastes the
//   whole sidecar, which Save sends whole; the backend validates either
//   (422 names the field);
// - Run solves the islanding variants on the saved project;
// - the report's tables are READ from `GET /island/report`, each with the
//   model behind it, the screening caveat, and its assumed rows tagged.
//   The panel derives nothing; it heads each of the report's groups (the
//   inputs, the hub-LP study, the island hours, and the island-hours
//   results of I4–I6) as the report orders them.
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { networkApi } from '../api/network'
import { nk } from '../utils/queryKeys'
import { openAssetControls, unitClass } from './islandControlsNav'
import { requirementsDiff } from './islandRequirementsDiff'
import { controlModeLabel, islandScenarioLabel } from '../plainNames'
import { displayName } from '../utils/displayName'
import { Play, Save } from 'lucide-react'
import {
  campusApi, errorText, isIslandConfigChanged, ISLAND_SCENARIOS,
  type IslandConfig, type IslandGroup, type IslandReport, type IslandScenario, type IslandSource, type IslandTable,
} from '../api/campusElectrical'
import type { IslandControlsState, UnitControl } from '../api/islandControls'
import { Btn, PageSection, Tag } from '../components/PageKit'
import CampusIslandCutsSection, { scenarioWords } from './CampusIslandCutsSection'
import { openBackupInputs, openFlowTargetInPlace, showResultsTab, withReturnFrom } from '../layout/flowNavigation'
import { useUIStore } from '../store/uiStore'
import { money } from '../utils/money'
import { CONTROL_FIELD_WORDS, ISLAND_REQUIREMENT_DEFAULTS, ISLAND_REQUIREMENT_LABELS, ISLAND_SOURCE_WORDS, notSetWords, PIPELINE_HOLDS_LABEL, pipelineHoldsWords } from './islandWords'
import type { IslandNote } from '../api/campusElectrical'

export const ISLAND_KEY = (name: string) => ['campusElectrical', 'island', name] as const
export const ISLAND_REPORT_KEY = (name: string) => ['campusElectrical', 'islandReport', name] as const

const INPUT = 'px-2 py-1 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20'
/** The requirements the form edits, each a tagged number. */
export const NUMBERS: [string, string][] = Object.entries(ISLAND_REQUIREMENT_LABELS)

type Tagged = { value: number; source: IslandSource }

const GROUP_TITLES: Record<IslandGroup, string> = {
  inputs: 'Inputs',
  study: 'Island study',
  hours: 'Island critical hours',
  static: 'Island steady state and short circuit',
  frequency: 'Island frequency',
}

/** Column headers in the user's words. The report's columns are the engine's contract
 *  (kept as they are in the data); a column not listed reads as its name with spaces. */
const COLUMN_WORDS: Record<string, string> = {
  field: 'Setting', island_settings: 'In the island settings', campus_file: 'In the campus file', value: 'Value', source: 'Source', unit: 'Unit', kind: 'Kind', scenario: 'Scenario', row: 'Limit', 'cost of island capability': 'Cost of island capability (per year)',
  'hours binding': 'Hours reached', 'sum of duals': 'Cost of the limit (per year)',
  status: 'Status', objective: 'Objective (per year)', period: 'Period', hour: 'Hour', event: 'Event', case: 'Case',
  viable: 'Viable', reason: 'Reason', assumed: 'Assumed inputs', ok: 'Passes', verdict: 'Verdict', detail: 'Detail',
  df_hz: 'Frequency shift (Hz)', delta_p_ac_mw: 'Power step (MW)', sync_df_hz: 'Sync frequency gap (Hz)',
  sync_dv_pu: 'Sync voltage gap (pu)', gate_ok: 'Gate passes', gate_problems: 'Gate problems',
  unit_id: 'Unit', control: 'Control mode', role: 'Role', p0_mw: 'Power before (MW)', p_mw: 'Power (MW)',
  q_mvar: 'Reactive power (MVAr)', k_mw_per_hz: 'Droop gain (MW/Hz)', saturated: 'At current limit',
  loading_pct: 'Loading (%)', bus: 'Bus', vm_pu: 'Voltage (pu)', in_band: 'In band', branch: 'Branch',
  ikss_max_ka: 'Max fault current (kA)', ikss_min_ka: 'Min fault current (kA)', ikss_min_end_ka: 'Min fault current, hot cables (kA)',
  ikss_min_n1_ka: 'Min fault current, one out (kA)', largest_out: 'Largest unit out', method_min: 'Min-current method',
  relay: 'Relay', fault_bus: 'Fault bus', timing: 'Timing', relay_ka: 'Relay current (kA)',
  initial_ka: 'Initial current (kA)', fault_total_ka: 'Total fault current (kA)', bypass_ka: 'Bypass current (kA)',
  pickup_ka: 'Pickup (kA)', s: 'Margin', grid_ikss_max_ka: 'Grid max fault current (kA)',
  grid_to_island: 'Grid-to-island ratio', relay_n1_ka: 'Relay current, one out (kA)', i_max_pu: 'Current limit (pu)',
  ik1_max_ka: '1-phase max (kA)', ik2_max_ka: '2-phase max (kA)', ik3_max_ka: '3-phase max (kA)',
  ik1_min_ka: '1-phase min (kA)', ik2_min_ka: '2-phase min (kA)', ik3_min_ka: '3-phase min (kA)',
  earth_path: 'Earth path', earth_assumed: 'Earth assumed', ic_e_ka: 'Earth current (kA)', note: 'Note',
  method: 'Method', trips: 'What trips', tried: 'Trips of all sources', earthed_grid: 'Earthed, grid', earthed_island: 'Earthed, island',
  lost_on_islanding: 'Lost on islanding', island_assumed: 'Island assumed', finding: 'Finding',
  i_pickup_e_ka: 'Earth pickup (kA)', relay_e_ka: 'Relay earth current (kA)', fault_e_ka: 'Fault earth current (kA)',
  grid_e_ka: 'Grid earth current (kA)', sensitivity: 'Sensitivity', direction: 'Direction', dp_source: 'Step source',
  ups_drops: 'UPS drops', dp_mw: 'Power step (MW)', rocof0_hz_per_s: 'Initial rate of change (Hz/s)',
  rocof_window_hz_per_s: 'Rate of change over window (Hz/s)', nadir_hz: 'Lowest frequency (Hz)',
  t_nadir_s: 'Time to lowest (s)', df_qss_hz: 'Settled shift (Hz)', t_return_s: 'Time to return (s)',
  collapse_s: 'Collapse time (s)', trip_s: 'Trip time (s)', binding: 'Limiting check', worst: 'Worst case', emt: 'EMT check',
  block: 'Block', blocks: "Blocks for this hour's load", needed_for: 'Time needed for', t_block_s: 'Block time (s)', i4_viable: 'Island load flow viable', i4_reason: 'Reason',
  dp_ac_mw: 'AC power step (MW)', import_lossless_mw: 'Import, lossless (MW)', losses_mw: 'Losses (MW)',
  e_mwh: 'Energy (MWh)', it_mw: 'IT load (MW)', rating_mw: 'Rating (MW)', must_last_s: 'Battery must last (s)', lasts_min: 'Battery empty or full after (min)', autonomy_s: 'Autonomy (s)', needed_s: 'Needed (s)',
  pickup_complete: 'Pickup complete', ready_s: 'Ready after (s)', dropped: 'Dropped', energy_mwh: 'Energy used (MWh)',
  join_s: 'Joins after (s)', until_s: 'Holds until (s)', import_mw: 'Import (MW)', feasible: 'Feasible',
  ramp_s: 'Ramp time (s)', shortfall_mw: 'Shortfall (MW)', ups: 'UPS', drops: 'Drops', first_drop_s: 'First drop (s)',
  t_online_s: 'Back online (s)', autonomy_ok: 'Autonomy enough',
}
/** A title inside a sentence: its first letter lowercased unless it starts an acronym ("UPS", "E1"). */
const inSentence = (t: string) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t)
const columnWords = (c: string) => COLUMN_WORDS[c] ?? (c.charAt(0).toUpperCase() + c.slice(1)).replace(/_/g, ' ')

/** The island requirement fields in words ("bridge_s" → "UPS bridge (s)"); a field not listed
 *  reads as its name with spaces. A dotted field is a frequency limit of a named mode. */
const FIELD_WORDS: Record<string, string> = {
  sustained_h: 'Sustained ride-through (h)', bridge_s: 'UPS bridge (s)', fuel_autonomy_h: 'Fuel autonomy (h)',
  fuel_tank_mwh: 'Fuel tank on site (MWh)', fuel_delivery_h: 'Time until a fuel delivery (h)', fuel_pipeline_holds: 'The fuel pipeline holds during a grid outage',
  genset_redundancy_n: 'Genset redundancy (N+k)', island_loss_mw: 'Losses of the island (MW)',
  battery_reserve_s: 'Battery must last after an outage (s)', gfm_margin: 'Grid-forming margin',
  i_max_sensitivity_pu: 'Current limits tried (pu)', relay_sensitivity: 'Relay sensitivity',
  gfl_min_case: 'Grid-following units in the minimum fault case',
  rocof_window_ms: 'Rate-of-change window (ms)', scenarios: 'Scenarios', linearised_uc: 'Linearised unit commitment',
  ride_through_storage: 'Ride-through storage', pickup_blocks: 'Pickup blocks',
  f_max_hz: 'Highest frequency (Hz)', f_min_hz: 'Lowest frequency (Hz)', qss_band_hz: 'Settled band (Hz)',
  rocof_hz_per_s: 'Rate of change (Hz/s)', rocof_hz_per_s_max: 'Rate of change (Hz/s)',
}
const fieldWords = (f: string) => {
  const control = CONTROL_FIELD_WORDS[f]
  if (control) return control.unit ? `${control.label} (${control.unit})` : control.label
  const [head, ...rest] = f.replace(/^frequency_limits\./, '').split('.')
  if (!rest.length) return FIELD_WORDS[f] ?? f.replace(/_/g, ' ')
  const field = rest.join('.')
  return `${head.replace(/_/g, ' ')}: ${(FIELD_WORDS[field] ?? field.replace(/_/g, ' ')).replace(/^./, c => c.toLowerCase())}`.replace(/^./, c => c.toUpperCase())
}

const valueWords = (v: IslandNote['settings']) =>
  v === null || v === undefined ? 'nothing' : Array.isArray(v) ? v.join(' / ') : typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v)

/** One note on what an edit of the island settings left in the campus file (`campus_island_sync`), as a sentence. */
export function islandNoteText(note: IslandNote): string {
  if (note.reason !== undefined) return note.reason
  const what = note.unit === 'requirements' ? 'Island requirements' : displayName(note.unit ?? '')
  if (!note.field) return `${what}: the campus file keeps its own control block, which was edited by hand.`
  return `${what}, ${inSentence(fieldWords(note.field))}: ${valueWords(note.settings)} in the island settings, ${valueWords(note.campus)} in the campus file.`
}

/** The campus file's home, Grid connection. In Guided it replaces the drawer's content (the user
 *  stays over the card, with one way back); in Expert it opens the panel. */
export function openCampusFile(): void {
  const ui = useUIStore.getState()
  if (ui.uiMode === 'guided') {
    openFlowTargetInPlace({ section: 'connection', panel: 'campusElectrical', component: null, entity: null, field: null })
  } else {
    withReturnFrom(() => useUIStore.getState().setSlidePanel('campusElectrical'))
  }
}

const sentence = (t: string) => t.charAt(0).toUpperCase() + t.slice(1)

/** An island limit's engine name in words: `Island-n1-down-bess_new` is "Island N-1: loss of
 *  BESS, downward reserve". A name that matches none stays as the old sentence form. */
const LIMIT_PATTERNS: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^island-n1-(up|down)-(.+)$/i, m => `Island N-1: loss of ${displayName(m[2])}, ${m[1].toLowerCase() === 'up' ? 'upward' : 'downward'} reserve`],
  [/^island-n1-settled-(.+)$/i, m => `Island N-1: loss of ${displayName(m[1])}, downward reserve once the frequency has settled`],
  [/^island-e2-up(?:-(.+))?$/i, m => `Island: largest load step, upward reserve${m[1] ? ` (${displayName(m[1])})` : ''}`],
  [/^island-reserve-(?:energy(?:-start)?|(?:steady|e\d|n1)-up.*-(?:start|end))-(.+)$/i, m => `Island: energy kept in ${displayName(m[1])} for an outage`],
  [/^island-reserve-(?:room(?:-start)?|(?:steady|e\d|n1)-down.*-(?:start|end))-(.+)$/i, m => `Island: room kept in ${displayName(m[1])} for an outage`],
  [/^island-e5-up$/i, () => 'Island: loss of the PV output, upward reserve'],
  [/^island-droop-(up|down)-(.+)$/i, m => `Island: droop of ${displayName(m[2])}, ${m[1].toLowerCase() === 'up' ? 'upward' : 'downward'} reserve`],
  [/^island-ups-bridge-(.+)$/i, m => `Island: UPS bridging, ${displayName(m[1])}`],
]
export function limitWords(raw: string): string {
  for (const [re, f] of LIMIT_PATTERNS) { const m = raw.match(re); if (m) return f(m) }
  return sentence(raw.replace(/_/g, ' '))
}

/** A cell longer than this stays on one line, its full text on hover. */
const LONG = 48

function cell(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toPrecision(6).replace(/\.?0+$/, '')
  if (Array.isArray(v)) return v.join(', ')
  if (typeof v === 'boolean') return v ? 'yes' : 'no'
  return String(v)
}

function ReportTable({ table }: { table: IslandTable }) {
  const assumed = new Set(table.assumed_rows)
  // A summary's note speaks of its last sentences, so it stands below them.
  const noteBelow = table.id.endsWith('_summary')
  const note = table.note && <p className="text-[11px] text-muted my-1" data-testid="island-table-note">{table.note}</p>
  return (
    <div data-testid={`island-table-${table.id}`} className="mb-4">
      <h4 className="text-[12.5px] font-semibold">{table.title}</h4>
      <p className="text-[11px] text-muted" data-testid="island-model">Model: {table.model}</p>
      <p className="text-[11px] text-muted italic mb-1" data-testid="island-caveat">{table.caveat}</p>
      {table.hours_note && (
        <p className="text-[11px] text-warn mb-1" data-testid="island-hours-note">{table.hours_note}</p>
      )}
      {table.cable_r_basis && (
        <p className="text-[11px] text-muted mb-1" data-testid="island-cable-r-basis">
          {table.cable_r_basis}
        </p>
      )}
      {!noteBelow && note}
      {table.id === 'binding' && (
        <p className="text-[11px] text-muted mb-1" data-testid="island-binding-note">
          Each limit's cost is its marginal value, so the costs do not add up to the cost of island capability.
        </p>
      )}
      {/* A table scrolls in its own box, and a long cell (a list of assumed
          inputs, a ledger reason) stays on one line with the full text on
          hover, so an island-hours table of many rows keeps its height. */}
      <div className="max-h-[420px] overflow-auto border border-border rounded" data-testid="island-table-scroll">
        <table className={`text-[12px] whitespace-nowrap ${table.id === 'costs' ? 'w-full' : ''}`}>
          <thead className="sticky top-0 bg-bg-2 z-10">
            <tr>{table.columns.map(c => <th key={c} className={`text-left font-medium px-2 ${table.id === 'costs' ? 'whitespace-normal align-bottom min-w-[96px]' : ''}`}>{columnWords(c)}</th>)}<th /></tr>
          </thead>
          <tbody>
            {table.rows.map((row, i) => (
              <tr key={i} className={table.id === 'costs' ? 'align-top' : undefined} data-assumed={assumed.has(i) ? 'yes' : 'no'}>
                {row.map((v, j) => {
                  const col = table.columns[j]
                  const text = ((table.id === 'requirements' && j === 0) || (table.id === 'differences' && col === 'field' && !String(v).includes(' '))) && typeof v === 'string' ? fieldWords(v)
                    : col === 'scenario' && typeof v === 'string' ? scenarioWords(v)
                    : col === 'status' && v === 'ok' ? 'OK'
                    : col === 'row' && typeof v === 'string' ? limitWords(v)
                    : (table.id === 'costs' || (table.id === 'binding' && col === 'sum of duals')) && typeof v === 'number' ? money(v, 'EUR')
                    : cell(v)
                  // A reason is a full sentence, read in place: it wraps rather than hides behind a hover.
                  if (table.id === 'costs' && col === 'reason') {
                    return <td key={j} data-testid="island-reason"
                      className="px-2 w-1/2 min-w-[200px] whitespace-normal text-left">{text}</td>
                  }
                  // A run's summary holds whole sentences: they wrap, so they are read without a hover.
                  if (text.length > LONG && table.id.endsWith('_summary'))
                    return <td key={j} className="px-2 min-w-[320px] max-w-[640px] whitespace-normal">{text}</td>
                  return text.length > LONG
                    ? <td key={j} className="px-2 max-w-[320px] truncate" title={text}>{text}</td>
                    : <td key={j} className="px-2">{text}</td>
                })}
                <td className="px-2">{assumed.has(i) && <Tag tone="warn">assumed</Tag>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {noteBelow && note}
    </div>
  )
}

export default function CampusIslandSection({ name }: { name: string }) {
  const qc = useQueryClient()
  const island = useQuery({ queryKey: ISLAND_KEY(name), queryFn: () => campusApi.island(name), retry: false })
  const [config, setConfig] = useState<IslandConfig | null>(null)
  const [text, setText] = useState('')
  const [textError, setTextError] = useState<string | null>(null)
  const [refusal, setRefusal] = useState<string | null>(null)
  // The sidecar changed since it was read (chat, the Guided card): the save is
  // refused (409) rather than dropping that change; Reload shows the new file.
  const [stale, setStale] = useState(false)
  const saved = island.data?.config ?? null
  // The raw editor shows what Save can send: the requirements once a sidecar exists, else the whole file.
  const rawOf = (c: IslandConfig | null) => (c ? JSON.stringify(saved ? c.requirements : c, null, 2) : '')
  const project = useUIStore(s => s.currentProject)
  const lists = {
    StorageUnit: useQuery({ queryKey: nk(project, 'storage_units'), queryFn: networkApi.getStorageUnits }).data,
    Generator: useQuery({ queryKey: nk(project, 'generators'), queryFn: networkApi.getGenerators }).data,
    Store: useQuery({ queryKey: nk(project, 'stores'), queryFn: networkApi.getStores }).data,
    Link: useQuery({ queryKey: nk(project, 'links'), queryFn: networkApi.getLinks }).data,
  }

  useEffect(() => {
    setConfig(saved)
    setText(rawOf(saved))
  }, [JSON.stringify(saved)])   // eslint-disable-line react-hooks/exhaustive-deps

  const edit = (next: IslandConfig) => { setConfig(next); setText(rawOf(next)); setTextError(null) }
  const diff = saved && config ? requirementsDiff(saved.requirements, config.requirements) : null
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ISLAND_KEY(name) })
    qc.invalidateQueries({ queryKey: ISLAND_REPORT_KEY(name) })
  }
  const save = useMutation({
    mutationFn: () => (saved
      ? campusApi.patchIsland(name, { requirements: diff!.patch }, island.data?.revision)
      : campusApi.saveIsland(name, config as IslandConfig, island.data?.revision)),
    onMutate: () => { setRefusal(null); setStale(false) },
    onSuccess: d => { qc.setQueryData(ISLAND_KEY(name), d); refresh() },
    onError: e => (isIslandConfigChanged(e) ? setStale(true) : setRefusal(errorText(e))),
  })
  const run = useMutation({
    mutationFn: () => campusApi.runIslandStudy(name),
    onMutate: () => setRefusal(null),
    onSuccess: refresh,
    onError: e => setRefusal(errorText(e)),
  })

  // A staged project: the study does not run on it, so the button says why instead of failing on a click.
  const studyRefusal = island.data?.study_refusal?.message
  const req = config?.requirements
  const dirty = saved ? !!diff && Object.keys(diff.patch).length > 0
    : config !== null && JSON.stringify(config) !== JSON.stringify(saved)
  const refused = diff?.refusals ?? []
  const setReq = (field: string, value: unknown) =>
    config && edit({ ...config, requirements: { ...config.requirements, [field]: value } })
  const toggleScenario = (sc: IslandScenario) => {
    if (!req) return
    const has = req.scenarios.includes(sc)
    setReq('scenarios', has ? req.scenarios.filter(s => s !== sc) : [...req.scenarios, sc])
  }

  return (
    <div data-testid="island-section" data-panel-section="island">
      <PageSection title="Island" hint="Ride-through, the instant of islanding, and the cost of island capability">
        {island.isError && <p className="text-[12px] text-danger mb-2">{errorText(island.error)}</p>}
        {refusal && <p className="text-[12px] text-danger mb-2" data-testid="island-refusal">{refusal}</p>}
        {stale && (
          <p role="alert" className="text-[12px] text-danger mb-2 flex gap-2 items-center" data-testid="island-stale">
            The island settings changed since you opened them. Reload and try again.
            <Btn onClick={() => { setStale(false); refresh() }}>Reload</Btn>
          </p>
        )}
        {island.isSuccess && !saved && (
          <p className="text-[12px] text-muted mb-2">
            {island.data.config_unreadable
              ?? 'This project has no island requirements yet. Paste an island config below and save it.'}
          </p>
        )}

        {req && (
          <div className="grid gap-2 mb-3" data-testid="island-form">
            <fieldset className="flex gap-3 items-center text-[12px]">
              <legend className="font-medium mr-2">Scenarios</legend>
              {ISLAND_SCENARIOS.map(sc => (
                <label key={sc} className="flex gap-1 items-center">
                  <input type="checkbox" checked={req.scenarios.includes(sc)} onChange={() => toggleScenario(sc)} />
                  {islandScenarioLabel(sc)}
                </label>
              ))}
            </fieldset>
            {NUMBERS.map(([field, label]) => {
              const tagged = req[field] as Tagged | undefined
              return (
                <div key={field} className="flex gap-2 items-center text-[12px]">
                  <span className="w-56">{label}</span>
                  <span id={`island-${field}`} data-testid={`island-${field}-value`}
                    className={tagged || !ISLAND_REQUIREMENT_DEFAULTS[field] ? 'w-28 font-mono' : 'flex-1 text-muted'}>
                    {tagged?.value ?? notSetWords(field, req.scenarios)}
                  </span>
                  {tagged?.source === 'assumed' ? <Tag tone="warn">assumed</Tag>
                    : tagged && <span className="text-muted" data-testid={`island-${field}-source`}>{ISLAND_SOURCE_WORDS[tagged.source] ?? tagged.source}</span>}
                </div>
              )
            })}
            <div className="flex gap-2 items-center text-[12px]">
              <span className="w-56">{PIPELINE_HOLDS_LABEL}</span>
              <span className="flex-1 text-muted" data-testid="island-fuel_pipeline_holds-value">
                {pipelineHoldsWords(req.fuel_pipeline_holds)}
              </span>
            </div>
            <p className="text-[11px] text-muted" data-testid="island-backup-home">
              The backup requirements are edited in Assets &amp; sizing.{' '}
              <button type="button" className="text-link underline underline-offset-2" data-testid="island-backup-open"
                onClick={() => openBackupInputs('Grid study')}>Edit them there ›</button>
            </p>
            <label className="flex gap-2 items-center text-[12px]">
              <input type="checkbox" checked={!!req.linearised_uc}
                     onChange={e => setReq('linearised_uc', e.target.checked)} />
              Linearised unit commitment for the fixed-size gensets (u may be fractional)
            </label>
            <UnitControlRows units={(island.data as IslandControlsState | undefined)?.unit_controls ?? null} lists={lists} />
          </div>
        )}

        <textarea
          aria-label="Island config"
          className={`${INPUT} w-full font-mono text-[11.5px] h-[200px]`}
          spellCheck={false}
          value={text}
          onChange={e => {
            setText(e.target.value)
            try {
              const parsed = JSON.parse(e.target.value)
              setConfig(saved && config ? { ...config, requirements: parsed } : parsed); setTextError(null)
            } catch { setTextError('not valid JSON yet') }
          }}
        />
        {textError && <p className="text-[11px] text-danger">{textError}</p>}
        {refused.length > 0 && (
          <ul role="alert" className="text-[11px] text-danger" data-testid="island-raw-refusals">
            {refused.map(r => <li key={r}>{r}</li>)}
          </ul>
        )}
        <div className="flex flex-wrap items-center justify-end gap-2 mt-2">
          <Btn onClick={() => save.mutate()} disabled={save.isPending || !dirty || !!textError || !config || refused.length > 0}>
            <Save size={13} /> Save island config
          </Btn>
          {studyRefusal && (
            <p id="island-study-refusal" data-testid="island-study-refusal"
              className="flex-1 min-w-[200px] text-[12px] text-muted">{studyRefusal}</p>
          )}
          <Btn onClick={() => run.mutate()} disabled={run.isPending || !saved || dirty || !!studyRefusal}
            aria-describedby={studyRefusal ? 'island-study-refusal' : undefined}>
            <Play size={13} /> {run.isPending ? 'Solving the variants…' : 'Run cost-of-islanding study'}
          </Btn>
        </div>

        {/* The report, the proposed cuts and the grid-forming settings are results: they
            live in Results › Control (W10 R3). The cuts' loop is started here. */}
        <p className="text-[12px] text-muted mt-3" data-testid="island-results-link">
          The island report, the frequency cuts and the grid-forming settings are in Results › Control.{' '}
          <button type="button" className="text-link underline underline-offset-2" data-testid="island-results-open"
            onClick={() => showResultsTab('island')}>Open Island & ride-through ›</button>
        </p>
        {saved && <CampusIslandCutsSection name={name} mode="actions" />}
      </PageSection>
    </div>
  )
}

/** Each converter's and UPS's control mode, read-only: the asset form's Controls block edits it
 *  (design DC-04). The unit name is the user's own asset name; the mode is in words. */
function UnitControlRows({ units, lists }: {
  units: Record<string, UnitControl> | null
  lists: Parameters<typeof unitClass>[1]
}) {
  if (!units) return null
  return (
    <div className="grid gap-1" data-testid="island-unit-controls">
      <p className="text-[12px] font-medium">Unit control modes</p>
      {Object.entries(units).map(([unit, u]) => {
        const type = unitClass(unit, lists)
        const mode = u.kind === 'ups' ? 'UPS ride-through settings' : controlModeLabel(u.control ?? '')
        return (
          <p key={unit} className="text-[12px]" data-testid={`island-unit-control-${unit}`}>
            {displayName(unit)}: {mode}
            {type
              ? <> · <button type="button" className="text-link underline underline-offset-2" data-testid={`island-unit-edit-${unit}`}
                  onClick={() => openAssetControls(type, unit)}>Edit in asset ›</button></>
              : <span className="text-muted"> · no asset of this name in the network, so there is no form to open</span>}
          </p>
        )
      })}
    </div>
  )
}

/** Where the governor model written for PSS/E does worse than the frequency check, above the check's result. */
function GovernorWarning({ table }: { table: IslandReport['tables'][number] }) {
  const notes = table.rows.filter(r => r[0] === 'governor_notes').map(r => String(r[1]))
  if (notes.length === 0) return null
  return (
    <div data-testid="island-governor-notes" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-1">
      {notes.map(x => <p key={x}>{x}</p>)}
    </div>
  )
}

export function IslandReportView({ report }: { report: IslandReport | undefined }) {
  if (!report) return null
  // A table with no rows says nothing a header can; they are named in one line instead.
  const tables = report.tables.filter(t => t.rows.length > 0)
  const empty = report.tables.filter(t => t.rows.length === 0)
  return (
    <div className="mt-4" data-testid="island-report">
      {report.missing.length > 0 && (
        <p className="text-[12px] text-muted mb-2" data-testid="island-missing">
          {tables.length > 0 && <>Ran: {tables.map(t => inSentence(t.title)).join('; ')}. </>}
          Not run yet: {report.missing.join(', ')}.{' '}
          They need the campus file (drafted in Grid connection) and a grid study run.{' '}
          <button type="button" className="text-link underline" data-testid="island-missing-link"
            onClick={openCampusFile}>
            Open Grid connection ›
          </button>
        </p>
      )}
      {empty.length > 0 && (
        <p className="text-[12px] text-muted mb-2" data-testid="island-empty">
          Nothing to report for this run: {empty.map(t => inSentence(t.title)).join('; ')}.
        </p>
      )}
      {tables.map((t, i) => (
        <div key={t.id}>
          {t.group !== tables[i - 1]?.group && (
            <h3 className="text-[13px] font-semibold mt-3 mb-1" data-testid="island-group">
              {GROUP_TITLES[t.group] ?? t.group}
            </h3>
          )}
          {t.id === 'freq_summary' && <GovernorWarning table={t} />}
          {/* the governor's notes stand in the box above; the report's table keeps them */}
          <ReportTable table={t.id === 'freq_summary' ? { ...t, rows: t.rows.filter(r => r[0] !== 'governor_notes') } : t} />
        </div>
      ))}
    </div>
  )
}
