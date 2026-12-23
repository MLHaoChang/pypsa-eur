// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// LOAD-PF-1: the campus checks again at a lower load power factor and at 1.0 (gridspine/static/campus_load_pf.py),
// said under the verdict they could turn. The equipment is the one the verdict is for; nothing is sized again.
import type { CheckStatus, LoadPfCaseRow, LoadPfLoadRow, LoadPfResults } from '../api/campusElectrical'
import { CHECK_LABEL, GENERIC_CHECK_LABEL } from '../components/gridReadiness/gridConnectionWords'
import { num } from './campusNumbers'
import { kindOption, samePf } from './loadKinds'

const pf = (v: number) => String(Number(v.toFixed(3)))

const BASIS: Record<LoadPfLoadRow['basis'], string> = {
  assumed: 'Assumed', simulated: 'Simulation of one design', stated: 'The load’s own demand',
}

/** "load power factor 0.9", or "load power factors 0.82 to 0.95" when the case gives its loads different ones. */
function atPf(loads: LoadPfLoadRow[], kase: LoadPfCaseRow['case']): string {
  const tried = loads.filter(l => l.case === kase).map(l => l.pf_case)
  const low = pf(Math.min(...tried)), high = pf(Math.max(...tried))
  return low === high ? `load power factor ${low}` : `load power factors ${low} to ${high}`
}

const at = (period: number | null, hour: number | null, kase?: string | null): string =>
  [period, hour == null ? null : `h${hour}`, kase].filter(x => x != null && x !== '').join(' · ')

function sentence(row: LoadPfCaseRow, base: CheckStatus, pfs: string): { text: string; tone: string } {
  const first = at(row.unsolved_period, row.unsolved_hour, row.unsolved_case)
  const gap = row.unsolved > 0
    ? ` no solution in ${row.unsolved === 1 ? `1 case (${first})` : `${row.unsolved} cases, first ${first}`}`
    : null
  if (row.status === 'pass' || row.status === 'fail') {
    // the digits of the table's Worst column: 21.8 beside a limit of 21.818 would read as a pass
    const value = row.value == null ? null : `${num(row.value, 3)}${row.unit ? ` ${row.unit}` : ''}`
    const facts = [value, at(row.worst_period, row.worst_hour)].filter(Boolean).join(', ')
    const verdict = row.status === 'pass' ? (base === 'pass' ? 'Also passes' : 'Passes') : base === 'pass' ? 'Pass, but fails' : 'Fails'
    const own = row.status === 'pass' && row.own_mvar
      ? ` Passes only with ${row.own_mvar} Mvar from the site's ${row.own_units} (${row.own_rating}).` : ''
    const also = gap ? ` The load flow also has${gap}.` : ''
    // a pass here says nothing about a check that has no verdict of its own
    const open = row.status === 'pass' && base !== 'pass' ? ' The check itself is still not judged.' : ''
    return { text: `${verdict} at ${pfs}${facts && `: ${facts}`}.${own}${also}${open}`, tone: row.status === 'pass' ? 'text-muted' : 'text-warn' }
  }
  return { text: `Not judged at ${pfs}${gap ? `: the load flow has${gap}` : ''}.`, tone: 'text-warn' }
}

/** The lines under one check. A check that fails as it is needs none: the other power
 *  factor cannot make it a pass. Nor does one judged in neither, for example without a limit in the grid code. */
export function LoadPfLines({ check, base, withMeasures, results }: {
  check: string; base: CheckStatus; withMeasures?: CheckStatus; results?: LoadPfResults | null
}) {
  if (!results?.rows) return null
  if (base === 'fail') {
    // the cases are solved with the equipment as it is, so they say nothing about a pass the measures would bring
    return withMeasures === 'pass' && results.rows.some(r => r.check === check)
      ? <p data-testid={`load-pf-measures-${check}`} className="text-[11px] mt-0.5 text-muted">The pass with measures was not checked at other load power factors.</p>
      : null
  }
  return (
    <>
      {results.rows.filter(r => r.check === check && !(r.status === 'unknown' && base === 'unknown')).map(r => {
        const { text, tone } = sentence(r, base, atPf(results.loads ?? [], r.case))
        return (
          <p key={r.case} data-testid={`load-pf-${r.case}-${check}`} className={`text-[11px] mt-0.5 ${tone}`}>
            {text}
          </p>
        )
      })}
    </>
  )
}

/** Under the table: which loads were varied and to what, or why nothing was. */
export function LoadPfSummary({ results, joint = false }: { results?: LoadPfResults | null; joint?: boolean }) {
  const small = 'text-[11px] text-muted mt-2'
  if (!results) {
    return <p data-testid="load-pf-summary" className={small}>This run did not check other load power factors. Run the study again to add them.</p>
  }
  if (results.error) {
    return <p data-testid="load-pf-summary" className="text-[11px] text-warn mt-2">The checks at other load power factors could not run: {results.error.replace(/\.$/, '')}. The results above still stand.</p>
  }
  const loads = results.loads ?? []
  const moved = (results.demands ?? []).filter(d => !samePf(d.pf, d.pf_project))
  const units = [...new Set(loads.map(l => l.unit))]
  const atOne = [...new Set((results.rows ?? []).filter(r => r.case === 'unity').map(r => `“${CHECK_LABEL[r.check as keyof typeof CHECK_LABEL] ?? GENERIC_CHECK_LABEL}”`))]
  const tried = (unit: string, kase: LoadPfCaseRow['case']) => loads.find(x => x.unit === unit && x.case === kase)
  const cell = (l?: LoadPfLoadRow) => (l ? pf(l.pf_case) : 'not varied')
  const simulated = loads.some(l => l.basis === 'simulated')
  const contradicted = [...new Map(loads.filter(l => l.project_kind).map(l => [l.unit, l])).values()]
  return (
    <div data-testid="load-pf-summary" className={small}>
      {units.length === 0
        ? <p>No load has an assumed power factor, so no other values were checked.</p>
        : (
          <details>
            <summary className="cursor-pointer">
              Checked again with other power factors for {units.length} {units.length === 1 ? 'load' : 'loads'}
            </summary>
            <p className="mt-1">
              {results.equipment === 'bought' ? 'With the least-cost purchases as they are' : 'With the equipment as described'}; nothing was sized again.
              {atOne.length > 0 && ` Power factor 1 was checked for ${atOne.join(' and ')} only.`}
            </p>
            <table className="mt-1">
              <thead><tr>
                <th className="font-normal pr-3 text-left">Load</th><th className="font-normal pr-3 text-right">Used</th>
                <th className="font-normal pr-3 text-right">Lower</th><th className="font-normal pr-3 text-left">Source of the lower value</th>
                <th className="font-normal text-right">Higher</th>
              </tr></thead>
              <tbody>
                {units.map(u => {
                  const lower = tried(u, 'lower')
                  return (
                    <tr key={u} className="border-t border-border">
                      <td className="pr-3">{u}</td>
                      <td className="pr-3 text-right font-mono tabular-nums">{pf(loads.find(l => l.unit === u)!.pf)}</td>
                      <td className="pr-3 text-right font-mono tabular-nums">{cell(lower)}</td>
                      <td className="pr-3">{lower ? BASIS[lower.basis] : ''}</td>
                      <td className="text-right font-mono tabular-nums">{cell(tried(u, 'unity'))}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {simulated && (
              <p className="mt-1">A thyristor rectifier without filters draws more reactive power than this, above all at part load. Enter its own power factor.</p>
            )}
          </details>
        )}
      <p className="mt-1">Other assumed values were not varied, and leading power factors were not checked.</p>
      {joint && units.length > 0 && <p data-testid="load-pf-joint" className="mt-1">The joint optimisation’s choice was not checked at other load power factors.</p>}
      {contradicted.map(l => (
        <p key={l.unit} data-testid={`load-pf-kind-${l.unit}`} className="text-warn mt-1">
          “{l.unit}”: the campus file says {l.load_kind ? kindOption(l.load_kind) : 'no load kind'}, but the project says {kindOption(l.project_kind!)}.
          The study used power factor {pf(l.pf)} from the file; the lower value is the one for {kindOption(l.project_kind!)}.
          Set the same kind in both and run the study again.
        </p>
      ))}
      {moved.map(d => (
        <p key={d.unit} data-testid={`load-pf-moved-${d.unit}`} className="text-warn mt-1">
          “{d.unit}”: the study used power factor {pf(d.pf)} from the campus file, but the project gives {d.pf_project < 0 ? `${pf(-d.pf_project)} leading` : pf(d.pf_project)}.
          Set the same value in both and run the study again.
        </p>
      ))}
    </div>
  )
}
