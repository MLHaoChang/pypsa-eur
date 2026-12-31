import type { LoadPfRow, LoadPfStatus } from '../../api/simulation'
import { openComponentField } from './openPanel'

const NAMED = 5
const quoted = (names: string[]) => {
  const shown = names.slice(0, NAMED).map(n => `“${n}”`)
  if (names.length > NAMED) shown.push(`${names.length - NAMED} more`)
  return shown.length < 2 ? shown.join('') : `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}`
}
const num = (pf: number) => String(Number(Math.abs(pf).toFixed(3)))
const pfText = (pf: number | null) => pf == null ? '–' : `${num(pf)}${pf < 0 ? ' leading' : ''}`

const defaultsText = (d: LoadPfStatus['load_pf_defaults'], it: boolean, other: string) =>
  [it && d?.it != null && `${d.it} for IT`, !!other && d?.other != null && `${d.other}${it ? ` for ${other}` : ''}`]
    .filter(Boolean).join(', ')

function assumedText(rows: LoadPfRow[], campusFile: boolean, defaults: LoadPfStatus['load_pf_defaults']): string | null {
  const open = rows.filter(r => r.source === 'assumed')
  if (!open.length) return null
  const links = open.filter(isLink).length, noun = rows.some(isLink) ? 'loads and links' : 'loads'
  const which = rows.length === 1 ? (links ? 'the link that draws power' : 'the load')
    : open.length === rows.length ? `all ${rows.length} ${noun}` : `${open.length} of ${rows.length} ${noun}`
  const why = campusFile ? 'neither the project nor the campus file gives one' : 'the project gives none'
  const used = defaultsText(defaults, open.some(r => r.kind === 'it'),
    [open.some(r => !isLink(r) && r.kind !== 'it') && 'other loads', links > 0 && 'links'].filter(Boolean).join(' and '))
  const how = !links ? 'the power factor or the reactive demand of the load'
    : links === open.length ? 'the power factor of the link in the campus file (Grid study)'
    : 'the power factor on the load, or for a link in the campus file (Grid study)'
  return `The power factor of ${which} is assumed, because ${why}${used && `: ${used}`}. To use your own, enter ${how}, then run again.`
}

const isLink = (r: LoadPfRow) => r.component === 'Link'

function sourceText(r: LoadPfRow): string {
  if (r.source === 'assumed' && isLink(r)) return 'Assumed (link that draws power)'
  if (r.source === 'assumed') return r.kind === 'it' ? 'Assumed (IT load)' : 'Assumed (other load)'
  if (r.source === 'campus file') return 'Entered in the campus file'
  const file = differs(r) ? `. Campus file: ${pfText(r.pf_campus_file)}` : ''
  if (r.source === 'load') return `Entered on the load${r.file_zero ? '. The grid file’s 0 Mvar is not used' : ''}${file}`
  const unused = r.pf_load != null ? `. The ${num(r.pf_load)} entered on the load is not used, because its reactive demand counts first` : ''
  return `From the project (entered or imported)${unused}${file}`
}
/** Different as shown: two numbers that read the same are no disagreement to act on. */
const differs = (r: LoadPfRow) => r.pf != null && r.pf_campus_file != null && pfText(r.pf) !== pfText(r.pf_campus_file)

/** Where the AC power flow took the reactive demand of the loads from (LOAD-PF-2, engine check E2-14). */
export default function LoadPfNote({ status }: { status: LoadPfStatus }) {
  const { load_mvar: run, load_pf_defaults: defaults } = status
  const changed = status.load_pf_changed ?? [], atOne = status.loads_at_pf_one ?? []
  const rows = run?.rows ?? [], links = run && atOne.length ? atOne : run?.links ?? []
  const shared = run?.shared_names ?? []
  const withLinks = rows.some(isLink)
  const apart = rows.filter(differs)
  const assumed = run ? assumedText(rows, run.campus_file && !shared.length, defaults) : null

  const warnings = [
    !run && atOne.length > 0
      && `This run counted loads without reactive demand at power factor 1, so the real line loading and losses can be higher than shown. Run again: the app then assumes ${defaults?.it} for IT and ${defaults?.other} for other loads.`,
    changed.length > 0
      && `The power factor of ${quoted(changed)} in the campus file has changed since this run, so the AC power flow is out of date. Run again.`,
    run?.error && (rows.length
      ? 'The campus file could not be read, so this run did not use the power factors in it. Correct the file in Grid study, then run again.'
      : `${run.error[0].toUpperCase()}${run.error.slice(1)}.`),
    shared.length > 0
      && `This run did not use the campus file's power factor${shared.length > 1 ? 's' : ''} for ${quoted(shared)}, because a load and a link have ${shared.length > 1 ? 'each of these names. For each name, rename' : 'that name. Rename'} one of the two in the project, give its unit in the campus file (Grid study) the same new name, then run again.`,
    links.length > 0
      && `This run counted ${quoted(links)} at power factor 1, so the real voltage can be lower and the line loading higher. Run again: the app then assumes ${defaults?.other}.`,
    apart.length === 1
      && `The project and the campus file give different power factors for ${quoted([apart[0].load])}: ${pfText(apart[0].pf)} and ${pfText(apart[0].pf_campus_file)}. This run used the project's. Correct the one that is wrong, then run again.`,
    apart.length > 1
      && `The project and the campus file give different power factors for ${quoted(apart.map(r => r.load))}. This run used the project's. Correct the ones that are wrong, then run again.`,
  ].filter((w): w is string => !!w)

  if (!warnings.length && !rows.length) return null
  return (
    <div data-testid="load-pf-note" className="flex flex-col gap-1 mb-2 text-[11px]">
      {warnings.map(w => <p key={w} className="text-warn">{w}</p>)}
      {assumed && <p className="text-muted">{assumed}</p>}
      {rows.length > 0 && (
        <details>
          <summary className="cursor-pointer text-text">Power factor of each load{withLinks && ' and link'}</summary>
          <table className="mt-1">
            <thead>
              <tr className="text-left text-muted">
                <th scope="col" className="pr-4 font-medium">{withLinks ? 'Load or link' : 'Load'}</th>
                <th scope="col" className="pr-4 font-medium">Power factor (at peak MW)</th>
                <th scope="col" className="font-medium">Source</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <tr key={`${r.component ?? 'Load'} ${r.load}`}>
                  <td className="pr-4">
                    <button type="button" className="text-link underline underline-offset-2"
                      onClick={() => openComponentField({ section: 'assets', panel: null, component: r.component ?? 'Load', entity: r.load, field: isLink(r) ? null : r.source === 'project' ? 'q_set' : 'load_pf' })}>
                      {r.load}
                    </button>
                  </td>
                  <td className="pr-4 font-mono">{pfText(r.pf)}</td>
                  <td>{sourceText(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.some(r => r.source === 'assumed' && isLink(r)) && (
            <p className="mt-1 text-muted">An electrolyser with a thyristor rectifier draws more reactive power at part load than this, so the real voltage can be lower.</p>
          )}
          {rows.some(r => r.source === 'assumed' && !isLink(r)) && (
            <p className="mt-1 text-muted">
              A reactive demand of 0 counts as not entered, except in an imported grid.
              {' For a load at power factor 1, enter 1 as the power factor of the load.'}
            </p>
          )}
        </details>
      )}
    </div>
  )
}
