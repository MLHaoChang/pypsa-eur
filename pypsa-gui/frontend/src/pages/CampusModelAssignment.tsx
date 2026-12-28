// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC 48: which dynamic model each unit of a PSS/E case has, from the case's
 * `model_assignment.csv` (gridspine `ASSIGNMENT_COLUMNS`). Expert gets the
 * per-unit table; Guided gets the units grouped by status. Both read one word
 * map, so a status has the same name in both modes. A status or note this
 * view has no words for gets one fallback sentence, never the engine's key.
 */
import { Tag } from '../components/PageKit'
import type { ModelAssignmentRow, PackIncomplete } from '../api/campusElectrical'
import { openCampusFile } from './CampusIslandSection'
import { ISLAND_SOURCE_WORDS } from './islandWords'
import { kindOption, LOAD_KINDS, NOT_STATED } from './loadKinds'

type Tone = 'ok' | 'warn' | 'err' | 'neutral'
interface StatusWords { tone: Tone; tag: string; count: string; key: string }

/** A load that is static because of its kind (another kind than IT, or not stated): by design, so no error. */
const STATIC_LOAD = 'static_load'
/** A genset written without a governor: gridspine calls it missing, with a note that says so. */
const NO_GOVERNOR = 'no_governor'
/** The statuses gridspine writes, in reading order (gridspine `STATUSES`), with the static load and the genset without a
 *  governor beside them. */
const STATUS: Record<string, StatusWords> = {
  modelled: { tone: 'ok', tag: 'Modelled', count: 'modelled', key: 'every value has a source' },
  placeholder: { tone: 'warn', tag: `${ISLAND_SOURCE_WORDS.assumed} values`, count: 'with assumed values',
    key: 'typical or assumed values, not the plant’s own' },
  pending: { tone: 'neutral', tag: 'Not written yet', count: 'not written yet',
    key: 'the model is named, its record waits for a public PSS/E layout' },
  [STATIC_LOAD]: { tone: 'neutral', tag: 'Static load', count: 'kept static', key: 'a constant load, with no dynamic model' },
  [NO_GOVERNOR]: { tone: 'err', tag: 'No governor', count: 'with no governor',
    key: 'the machine is written, but its engine keeps a constant power' },
  missing: { tone: 'err', tag: 'No model', count: 'with no model', key: 'no dynamic model for this unit' },
}
const UNKNOWN = 'unknown'
const UNKNOWN_WORDS: StatusWords = { tone: 'neutral', tag: 'Unknown', count: 'with an unknown status',
  key: 'the study gave a status this view cannot word yet' }

const isStatic = (r: ModelAssignmentRow) =>
  r.status === 'missing' && r.kind === 'load' && r.load_kind !== undefined && r.load_kind !== 'it'
const statusOf = (r: ModelAssignmentRow) =>
  isStatic(r) ? STATIC_LOAD
    : r.status === 'missing' && r.note.startsWith('no governor:') ? NO_GOVERNOR
    : r.status in STATUS && r.status !== STATIC_LOAD && r.status !== NO_GOVERNOR ? r.status : UNKNOWN
const words = (s: string) => STATUS[s] ?? UNKNOWN_WORDS

const NO_DIP = 'The case does not show how it rides through a voltage dip.'

const shareNote = (fel: number) =>
  `The electronic share of ${fel.toFixed(2)} is assumed for a whole data centre, fans included. If cooling is a load of its own here, part of it is counted twice.`

/** What a static load's row says, from its kind. */
function staticNote({ load_kind: kind, kind_source, contradicts: c }: ModelAssignmentRow): string {
  if (c) return `The campus file says ${kindOption(c.campus_file)}, but the project now says ${kindOption(c.site_facts)}. Neither is used, so the load stays static in the .raw. ${NO_DIP}`
  if (kind == null) return `${kind_source === 'user' ? `Its load kind is set to “${NOT_STATED}”` : 'Its load kind is not stated'}, so it stays static in the .raw. ${NO_DIP}`
  const known = kind in LOAD_KINDS ? `${LOAD_KINDS[kind].note} ` : ''
  return `${known}The app has no load model for this kind yet, so the load stays static in the .raw. ${NO_DIP}`
}

/** The grid's own equivalent machine is named as the connection, every other unit by its campus id. */
export const unitName = (r: ModelAssignmentRow) => (r.kind === 'grid' ? 'Grid connection' : r.unit_id)

const KIND: Record<string, string> = {
  grid: 'grid', genset: 'genset', bess: 'battery', pv: 'PV', wind: 'wind', fuel_cell: 'fuel cell',
  ups: 'UPS', load: 'load', compensator: 'compensator',
}
const kindWords = (k: string) => KIND[k] ?? k.replace(/_/g, ' ')

/** "A, B and C". */
function list(items: string[]): string {
  return items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`
}

/** The engine's note (gridspine `model_assignment` and the bundle's omission reasons) in plain words;
 *  `null` for a note that only repeats the row's status. */
export function noteWords(note: string): string | null {
  if (note === '' || note === 'every value sourced' || note === 'no dynamic record') return null
  const steam = /^steam turbine of combined-cycle (\S+); GENSAL for a round-rotor GENROU \(assumed\); (.+)$/.exec(note)
  if (steam) {
    const rest = noteWords(steam[2])
    // the gas turbine is a genset, so its unitName is its id
    return `The steam turbine of ${steam[1]} is modelled as a machine of its own. It follows ${steam[1]} with a delay and uses an assumed machine model.${rest ? ` ${rest}` : ''}`
  }
  const ungoverned = /^no governor: the one this tool drafts is (.+) at an inertia of (\S+) s, .+? the governor's data(?:; (.+))?$/.exec(note)
  if (ungoverned) {
    const rest = noteWords(ungoverned[3] ?? '')
    return `The governor that the app can draft is ${ungoverned[1]} at an inertia of ${ungoverned[2]} s, so none is written. Ask the supplier for the governor’s data.${rest ? ` ${rest}` : ''}`
  }
  if (note.startsWith('infinite bus')) return 'The grid is an infinite source until the island trip.'
  const assumed = /^typical or assumed values: (.+) \(see Drafted values\)$/.exec(note)
  if (assumed) {
    const parts = assumed[1].split(', ').map(p => p.replace(/^(\S+) (\d+)$/, '$1 ($2)'))
    return `Assumed values in ${list(parts)}. The README lists each one.`
  }
  const pending = /^(\S+): parameters by name in gfm_models\.csv, record pending/.exec(note)
  if (pending) return `Its ${pending[1]} parameters are in gfm_models.csv. The record waits for a public PSS/E layout.`
  if (note.startsWith('omitted from this .dyr'))
    return 'Not in this .dyr. The PSS/E v35 pack gives it the generic WECC converter set, with assumed values.'
  if (note.startsWith('DC load model')) {
    const csv = /parameters by name in (\S+\.csv)/.exec(note)
    return `${csv ? `Its DC load parameters are in ${csv[1]}. ` : ''}No DC load model has a public PSS/E layout yet, so the load stays static in the .raw.`
  }
  if (note.startsWith('a STATCOM')) return 'No dynamic model is drafted for a STATCOM.'
  if (note.startsWith('a genset without island data')) return 'The island data give it no inertia, droop or excitation to draft from.'
  if (note.startsWith('a UPS')) return 'A UPS rides on its battery and needs no network model.'
  if (note.startsWith('a grid-following converter')) return 'A grid-following converter needs the maker’s parameters, and none are given.'
  return 'The study gave a note this view cannot word yet.'
}

/** Up to five names in quotes, then "and N more". */
function quoted(names: string[]): string {
  const shown = names.slice(0, NAMES_SHOWN).map(n => `“${n}”`)
  return list(names.length > NAMES_SHOWN ? [...shown, `${names.length - NAMES_SHOWN} more`] : shown)
}

/** What an incomplete PSS/E case must say before anyone downloads it; null for a complete one. `many`: said once of
 *  several cases that all lack the same. */
export function incompleteWords(pack: PackIncomplete | null | undefined, many = false): string | null {
  if (!pack) return null
  const governor = pack.no_governor ?? []
  const dynamics = pack.no_dynamics ?? []
  const [have, runs] = many ? ['They have', 'their'] : ['It has', 'its']
  return [
    many ? 'These cases are incomplete.' : 'This case is incomplete.',
    governor.length > 0 && `${have} no governor for ${quoted(governor)}, so ${governor.length === 1 ? 'that engine’s power stays' : 'the power of those engines stays'} constant.`,
    dynamics.length > 0 && `${have} no dynamic model for ${quoted(dynamics)}, because the campus file gives no island data for ${dynamics.length === 1 ? 'it' : 'them'}.`,
    `Don’t use a frequency from ${runs} island runs, even if it looks plausible.`,
    governor.length > 0 && `Ask the supplier for the governor’s data and add it to the .dyr file for your PSS/E version${many ? ', in each case' : ''}.`,
    dynamics.length > 0 && 'Add the island data in the campus file, then run the study again.',
  ].filter(Boolean).join(' ')
}

/** What the gap means for the EMT results judged against such a case; null for a complete one. */
export function incompleteResultWords(pack: PackIncomplete | null | undefined): string | null {
  if (!pack) return null
  const lacks = [
    (pack.no_governor ?? []).length > 0 && `no governor for ${quoted(pack.no_governor!)}`,
    (pack.no_dynamics ?? []).length > 0 && `no dynamic model for ${quoted(pack.no_dynamics!)}`,
  ].filter(Boolean).join(' and ')
  return `This case was written ${lacks ? `with ${lacks}` : 'incomplete'}. Checks of active power and frequency that would pass are therefore not judged; a fail stays a fail.`
}

/** The statuses present, in `STATUS` order then unknown, with their units' names. */
export function statusGroups(rows: ModelAssignmentRow[]): [string, string[]][] {
  return [...Object.keys(STATUS), UNKNOWN]
    .map(s => [s, rows.filter(r => statusOf(r) === s).map(unitName)] as [string, string[]])
    .filter(([, units]) => units.length > 0)
}

/** True when no campus unit (the grid's own equivalent left out) is modelled with every value sourced. */
export function noSourcedUnit(rows: ModelAssignmentRow[]): boolean {
  return !rows.some(r => r.kind !== 'grid' && r.status === 'modelled')
}

function StatusTag({ status }: { status: string }) {
  const w = words(status)
  return <Tag tone={w.tone}>{w.tag}</Tag>
}

const NAMES_SHOWN = 5

/** Loads kept static that the campus file can settle, up to five by name, and the way to it. */
function OpenLoads({ rows, testid, say }: {
  rows: ModelAssignmentRow[]; testid: string; say: (names: string, one: boolean) => string
}) {
  const loads = rows.map(unitName)
  if (loads.length === 0) return null
  const names = loads.length > NAMES_SHOWN ? [...loads.slice(0, NAMES_SHOWN), `${loads.length - NAMES_SHOWN} more`] : loads
  return (
    <p data-testid={testid} className="text-[11px] text-warn mt-1">
      {say(list(names), loads.length === 1)}{' '}
      <button type="button" className="text-link underline" onClick={openCampusFile}>Campus file ›</button>
    </p>
  )
}

/** The loads nobody was asked about, and those whose kind in the file the project now contradicts. A load the user left
 *  open is in neither: the user has answered. */
function LoadsToSettle({ rows }: { rows: ModelAssignmentRow[] }) {
  const open = rows.filter(r => isStatic(r) && r.load_kind === null)
  return (
    <>
      <OpenLoads rows={open.filter(r => r.contradicts)} testid="model-assignment-contradicts"
        say={(names, one) => one
          ? `The campus file and the project give different load kinds for ${names}, so it is kept as a static load. Choose its kind in the campus file, then run the study again.`
          : `The campus file and the project give different load kinds for ${names}, so they are kept as static loads. Choose their kinds in the campus file, then run the study again.`} />
      <OpenLoads rows={open.filter(r => !r.contradicts && r.kind_source !== 'user')} testid="model-assignment-not-stated"
        say={(names, one) => one
          ? `The load kind of ${names} is not stated, so it is kept as a static load. Choose it in the campus file, then run the study again.`
          : `The load kinds of ${names} are not stated, so they are kept as static loads. Choose them in the campus file, then run the study again.`} />
    </>
  )
}

/** The visible key of the status chips present (UX #1199). */
function ChipKey({ statuses }: { statuses: string[] }) {
  return (
    <p data-testid="model-assignment-key" aria-label="Chip key" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted mt-1">
      <span>Key:</span>
      {statuses.map(s => (
        <span key={s} className="inline-flex items-center gap-1"><StatusTag status={s} /><span>{words(s).key}</span></span>
      ))}
    </p>
  )
}

export function ModelAssignment({ rows, guided }: { rows: ModelAssignmentRow[] | null | undefined; guided: boolean }) {
  if (rows === undefined) return null
  if (rows === null) {
    return (
      <p data-testid="model-assignment-none" className="text-[11px] text-muted mt-1">
        This case has no list of unit models: it comes from an older run. Run the study again in the Grid study panel to see it.
      </p>
    )
  }
  const groups = statusGroups(rows)
  const after = (
    <>
      <ChipKey statuses={groups.map(([s]) => s)} />
      <LoadsToSettle rows={rows} />
      {noSourcedUnit(rows) && (
        <p data-testid="model-assignment-honest" className="text-[11px] text-muted mt-1">
          No campus unit has a model with every value sourced yet. The TSO’s study runs on typical values until the plant’s own data replace them.
        </p>
      )}
    </>
  )
  if (guided) {
    return (
      <div data-testid="model-assignment-guided" className="mt-1 text-[12px]">
        <p className="text-muted">Dynamic models in this case</p>
        <ul className="space-y-0.5">
          {groups.map(([s, units]) => (
            <li key={s} data-testid={`model-assignment-group-${s}`} className="flex flex-wrap items-center gap-1.5">
              <StatusTag status={s} /><span>{list(units)}</span>
            </li>
          ))}
        </ul>
        {after}
      </div>
    )
  }
  return (
    <>
      <details data-testid="model-assignment-expert" className="mt-1 text-[11px]">
        <summary className="cursor-pointer text-muted">
          Model assignment · {rows.length} {rows.length === 1 ? 'unit' : 'units'}: {groups.map(([s, u]) => `${u.length} ${words(s).count}`).join(', ')}
        </summary>
        <div className="overflow-x-auto">
          <table className="mt-1 w-full">
            <thead>
              <tr className="text-left text-muted">
                <th className="font-normal pr-3">Unit</th><th className="font-normal pr-3">Kind</th>
                <th className="font-normal pr-3">Dynamic records</th><th className="font-normal pr-3">Status</th>
                <th className="font-normal">Note</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <tr key={r.unit_id} data-testid={`model-assignment-row-${r.unit_id}`} className="align-top">
                  <td className="pr-3 whitespace-nowrap">{unitName(r)}</td>
                  <td className="pr-3 whitespace-nowrap">{kindWords(r.kind)}</td>
                  <td className="pr-3 whitespace-nowrap font-mono">{r.records || '—'}</td>
                  <td className="pr-3 whitespace-nowrap"><StatusTag status={statusOf(r)} /></td>
                  <td>{(isStatic(r) ? staticNote(r) : noteWords(r.note)) ?? '—'}{r.assumed_fel !== undefined && ` ${shareNote(r.assumed_fel)}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      {after}
    </>
  )
}
