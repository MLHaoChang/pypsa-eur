// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// What the campus file took from the latest solve and what it kept (GridSpine
// coherence 02). The backend writes each sentence once (services/campus_follow);
// here they are only placed: in the results (Expert) and on the Guided tile.
import { useState } from 'react'
import type { CampusFollowLine } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import { openCampusFile } from './CampusIslandSection'

const SHOWN = 5
const TILE_SHOWN = 2

/** How the backend starts the refusal of a campus file that cannot follow the solve. */
const NOT_RUN = 'The grid checks did not run.'
export const isCampusFileRefusal = (text: string | null | undefined) => !!text?.includes(NOT_RUN)

/** The campus file's own block, in Expert and in Guided. */
export function CampusFileLink() {
  return (
    <button type="button" data-testid="campus-follow-link" className="text-link underline underline-offset-2"
      onClick={() => {
        openCampusFile()
        useUIStore.getState().requestPanelSection('campusElectrical', 'campus_file')
      }}>
      Campus file ›
    </button>
  )
}

function Fold({ more, open, onToggle }: { more: number; open: boolean; onToggle: () => void }) {
  if (more <= 0) return null
  return (
    <button type="button" aria-expanded={open} onClick={onToggle}
      className="self-start text-link underline underline-offset-2">
      {open ? 'Show fewer' : `(${more} more) Show all`}
    </button>
  )
}

function Lines({ lines }: { lines: CampusFollowLine[] }) {
  return (
    <ul className="flex flex-col gap-1">
      {lines.map(l => <li key={l.text} className={l.check ? 'text-warn' : 'text-muted'}>{l.text}</li>)}
    </ul>
  )
}

/** The block under the results' out-of-date line. The backend sorts the lines to check first. */
export function CampusFollowBlock({ lines = [] }: { lines?: CampusFollowLine[] }) {
  const [open, setOpen] = useState(false)
  if (lines.length === 0) return null
  return (
    <section data-testid="campus-follow" aria-label="Campus file and the latest solve"
      className="flex flex-col gap-1.5 rounded border border-border px-3 py-2 text-[12px]">
      <h4 className="text-[12.5px] font-semibold">Campus file and the latest solve</h4>
      <Lines lines={open ? lines : lines.slice(0, SHOWN)} />
      <div className="flex flex-wrap gap-3">
        <Fold more={lines.length - SHOWN} open={open} onToggle={() => setOpen(o => !o)} />
        {lines.some(l => l.check) && <CampusFileLink />}
      </div>
    </section>
  )
}

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

/** The lines that need no check, counted: values that follow the solve, and elements that went. */
function restText(rest: CampusFollowLine[]) {
  const gone = rest.filter(l => l.kind === 'removed').length
  const values = rest.reduce((n, l) => n + (l.kind === 'removed' ? 0 : l.values ?? 1), 0)
  if (values === 0) return `${count(gone, 'element')} removed after the latest solve.`
  return `${count(values, 'value')} updated from the latest solve${gone > 0 ? `, ${count(gone, 'element')} removed` : ''}.`
}

/** The Guided tile: the lines to check, two at first, and a count of the rest. */
export function CampusFollowTile({ lines = [] }: { lines?: CampusFollowLine[] }) {
  const [open, setOpen] = useState(false)
  const check = lines.filter(l => l.check)
  const rest = lines.filter(l => !l.check)
  if (lines.length === 0) return null
  return (
    <div data-testid="hub-campus-follow" className="flex flex-col gap-1 text-[11.5px]">
      {check.length > 0 && <Lines lines={open ? check : check.slice(0, TILE_SHOWN)} />}
      <Fold more={check.length - TILE_SHOWN} open={open} onToggle={() => setOpen(o => !o)} />
      {rest.length > 0 && <p className="text-muted">{restText(rest)}</p>}
    </div>
  )
}
