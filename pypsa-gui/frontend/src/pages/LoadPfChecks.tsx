// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// LOAD-PF-1: the campus checks again at a lower load power factor and at 1.0 (gridspine/static/campus_load_pf.py),
// said under the verdict they could turn. The equipment is the one the verdict is for; nothing is sized again.
import type { CheckStatus, LoadPfCaseRow, LoadPfLoadRow, LoadPfResults } from '../api/campusElectrical'

const pf = (v: number) => String(Number(v.toFixed(3)))

/** "load power factor 0.9", or "load power factors 0.82 to 0.95" when the case gives its loads different ones. */
function atPf(loads: LoadPfLoadRow[], kase: LoadPfCaseRow['case']): string {
  const tried = loads.filter(l => l.case === kase).map(l => l.pf_case)
  const low = pf(Math.min(...tried)), high = pf(Math.max(...tried))
  return low === high ? `load power factor ${low}` : `load power factors ${low} to ${high}`
}

function sentence(row: LoadPfCaseRow, base: CheckStatus, at: string): { text: string; tone: string } {
  const value = row.value == null ? '' : `: ${Number(row.value.toPrecision(3))}${row.unit ? ` ${row.unit}` : ''}`
  const when = row.worst_period == null ? '' : ` in ${row.worst_period}${row.worst_hour == null ? '' : `, hour ${row.worst_hour}`}`
  if (row.status === 'fail') {
    return { text: `${base === 'pass' ? 'Pass, but fails' : 'Fails'} at ${at}${value}${when}.`, tone: 'text-warn' }
  }
  if (row.status === 'pass') return { text: `Also passes at ${at}${value}${when}.`, tone: 'text-muted' }
  return { text: `Not judged at ${at}.`, tone: 'text-warn' }
}

/** The lines under one check. A check that fails as it is needs none: the other power
 *  factor cannot make it a pass. Nor does one judged in neither, for example without a limit in the grid code. */
export function LoadPfLines({ check, base, results }: { check: string; base: CheckStatus; results?: LoadPfResults | null }) {
  if (!results?.rows || base === 'fail') return null
  return (
    <>
      {results.rows.filter(r => r.check === check && !(r.status === 'unknown' && base === 'unknown')).map(r => {
        const { text, tone } = sentence(r, base, atPf(results.loads ?? [], r.case))
        return (
          <p key={r.case} data-testid={`load-pf-${r.case}-${check}`} className={`text-[11px] mt-0.5 ${tone}`}>
            {text}{r.detail && ` ${r.detail[0].toUpperCase()}${r.detail.slice(1)}`}
          </p>
        )
      })}
    </>
  )
}

/** Under the table: which loads were varied and to what, or why nothing was. */
export function LoadPfSummary({ results }: { results?: LoadPfResults | null }) {
  const line = 'text-[11px] text-muted mt-2'
  if (!results) {
    return <p data-testid="load-pf-summary" className={line}>This run did not check other load power factors. Run the study again to add them.</p>
  }
  if (results.error) {
    return <p data-testid="load-pf-summary" className="text-[11px] text-warn mt-2">The checks at other load power factors could not run: {results.error}</p>
  }
  const loads = results.loads ?? []
  const moved = (results.demands ?? []).filter(d => Math.abs(d.pf - d.pf_project) >= 5e-4)
  const units = [...new Set(loads.map(l => l.unit))]
  const tried = (unit: string, kase: LoadPfCaseRow['case']) => {
    const l = loads.find(x => x.unit === unit && x.case === kase)
    return l ? pf(l.pf_case) : 'not varied'
  }
  return (
    <div data-testid="load-pf-summary" className={line}>
      {units.length === 0
        ? <p>No load has an assumed power factor, so none was varied.</p>
        : (
          <details>
            <summary className="cursor-pointer">
              Checked again with other power factors for {units.length} {units.length === 1 ? 'load' : 'loads'}
            </summary>
            <p className="mt-1">
              {results.equipment === 'bought' ? 'With the purchased assets as they are' : 'With the equipment as described'}; nothing was sized again.
              Other assumed values were not varied.
            </p>
            <table className="mt-1">
              <thead><tr className="text-left">
                <th className="font-normal pr-3">Load</th><th className="font-normal pr-3">Used</th>
                <th className="font-normal pr-3">Lower</th><th className="font-normal">Higher</th>
              </tr></thead>
              <tbody>
                {units.map(u => (
                  <tr key={u} className="border-t border-border tabular-nums">
                    <td className="pr-3">{u}</td><td className="pr-3">{pf(loads.find(l => l.unit === u)!.pf)}</td>
                    <td className="pr-3">{tried(u, 'lower')}</td><td>{tried(u, 'unity')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        )}
      {moved.map(d => (
        <p key={d.unit} data-testid={`load-pf-moved-${d.unit}`} className="text-warn mt-1">
          {d.unit}: the study used power factor {pf(d.pf)} from the campus file; the project gives {d.pf_project < 0 ? `${pf(-d.pf_project)} leading` : pf(d.pf_project)}.
        </p>
      ))}
    </div>
  )
}
