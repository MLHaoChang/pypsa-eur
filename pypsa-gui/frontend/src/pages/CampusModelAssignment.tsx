// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * DC 48: which dynamic model each unit of a PSS/E case has, from the case's
 * `model_assignment.csv` (gridspine `ASSIGNMENT_COLUMNS`). Expert gets the
 * per-unit table; Guided gets the units grouped by status in plain words.
 * A status the app does not know yet is shown as written, never dropped.
 */
import { Tag } from '../components/PageKit'
import type { ModelAssignmentRow } from '../api/campusElectrical'

type Tone = 'ok' | 'warn' | 'err' | 'neutral'

/** The statuses gridspine writes today, in reading order, with their plain words. */
const STATUS: Record<string, { tone: Tone; tag: string; guided: string }> = {
  modelled: { tone: 'ok', tag: 'modelled', guided: 'Modelled, every value sourced' },
  placeholder: { tone: 'warn', tag: 'placeholder', guided: 'Typical or assumed values, not the plant’s own' },
  pending: { tone: 'neutral', tag: 'pending', guided: 'Model named, record not written yet' },
  missing: { tone: 'err', tag: 'no model', guided: 'No dynamic model' },
}

function words(status: string) {
  return STATUS[status] ?? { tone: 'neutral' as Tone, tag: status || 'unknown', guided: status || 'Unknown' }
}

/** The statuses present, known ones in `STATUS` order, then any other in the order met. */
export function statusGroups(rows: ModelAssignmentRow[]): [string, string[]][] {
  const known = Object.keys(STATUS)
  const order = [...known, ...rows.map(r => r.status).filter(s => !known.includes(s))]
  return [...new Set(order)]
    .map(s => [s, rows.filter(r => r.status === s).map(r => (r.kind === 'grid' ? 'the grid connection' : r.unit_id))] as [string, string[]])
    .filter(([, units]) => units.length > 0)
}

/** True when no campus unit (the grid's own equivalent left out) is modelled with every value sourced. */
export function noSourcedUnit(rows: ModelAssignmentRow[]): boolean {
  return !rows.some(r => r.kind !== 'grid' && r.status === 'modelled')
}

export function ModelAssignment({ rows, guided }: { rows: ModelAssignmentRow[] | null | undefined; guided: boolean }) {
  if (rows === undefined) return null
  if (rows === null) {
    return (
      <p data-testid="model-assignment-none" className="text-[11px] text-muted mt-1">
        This case has no list of unit models: it comes from an older run. Run the study again to see it.
      </p>
    )
  }
  const honest = noSourcedUnit(rows) && (
    <p data-testid="model-assignment-honest" className="text-[11px] text-muted mt-1">
      No campus unit has a model with every value sourced yet. The TSO’s study runs on typical values until the plant’s own data replace them.
    </p>
  )
  if (guided) {
    return (
      <div data-testid="model-assignment-guided" className="mt-1 text-[12px]">
        <p className="text-muted">Dynamic models in this case</p>
        <ul className="list-disc pl-4">
          {statusGroups(rows).map(([s, units]) => (
            <li key={s} data-testid={`model-assignment-group-${s}`}>
              {words(s).guided}: {units.join(', ')}
            </li>
          ))}
        </ul>
        {honest}
      </div>
    )
  }
  return (
    <>
    <details data-testid="model-assignment-expert" className="mt-1 text-[11px]">
      <summary className="cursor-pointer text-muted">
        Model assignment, {rows.length} {rows.length === 1 ? 'unit' : 'units'}
        {' · '}{statusGroups(rows).map(([s, u]) => `${u.length} ${words(s).tag}`).join(', ')}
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
                <td className="pr-3 whitespace-nowrap">{r.unit_id}</td>
                <td className="pr-3 whitespace-nowrap">{r.kind}</td>
                <td className="pr-3 whitespace-nowrap font-mono">{r.records || '—'}</td>
                <td className="pr-3"><Tag tone={words(r.status).tone}>{words(r.status).tag}</Tag></td>
                <td>{r.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
    {honest}
    </>
  )
}
