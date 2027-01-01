// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import type { SearchHit, SearchProps } from '../ui/contracts'
import { Dialog } from '../ui/Dialog'
import { shiftEnterLabel } from '../utils/platformKeys'

/** The groups, in the order they stand in. */
const GROUPS: Record<SearchHit['kind'], string> = {
  command: 'Commands',
  step: 'Pages',
  project: 'Projects',
  value: 'Values',
  unit: 'Parts of the site',
  version: 'Saved versions',
  result: 'Results',
}
const KINDS = Object.keys(GROUPS) as SearchHit['kind'][]

export function Search({ open, onClose, text, onText, hits, more, onPick, onGuide, only }: SearchProps) {
  const base = useId()
  const field = useRef<HTMLInputElement>(null)
  const [chosen, setChosen] = useState<{ id: string; text: string } | null>(null)
  const rows = KINDS.flatMap(kind => hits.filter(h => h.kind === kind))
  // A row that cannot be opened can still have an explanation.
  const usable = rows.filter(h => !h.disabled || h.guide)
  // The row chosen by hand holds while the text stays and the row is there; else the first that can be opened.
  const byHand = chosen?.text === text ? usable.find(h => h.id === chosen.id) : undefined
  const current = byHand ?? usable.find(h => !h.disabled) ?? usable[0]
  const idOf = (hit: SearchHit) => `${base}-${rows.indexOf(hit)}`
  const currentId = current && idOf(current)
  const choose = (hit: SearchHit | undefined) => { if (hit) setChosen({ id: hit.id, text }) }

  // After the dialog, which would take its first button: the close cross.
  useEffect(() => { if (open) field.current?.focus() }, [open])

  useEffect(() => {
    if (open && currentId) document.getElementById(currentId)?.scrollIntoView?.({ block: 'nearest' })
  }, [open, currentId])

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const at = current ? usable.indexOf(current) : -1
      choose(usable[at + (e.key === 'ArrowDown' ? 1 : -1)])
    } else if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
      e.preventDefault()
      if (!current) return
      if (e.shiftKey && current.guide) onGuide?.(current)
      else if (!current.disabled) onPick(current)
    }
  }

  const none = only === 'project' ? 'No project found.' : 'Nothing found. Try other words.'
  const count = more ? `The best ${rows.length} are shown. Type more to narrow it down.` : `${rows.length} shown`
  const title = only === 'project' ? 'Switch project' : 'Search'
  return (
    <Dialog closeBeside onClose={onClose} open={open} title={title}>
      <input
        aria-activedescendant={currentId}
        aria-autocomplete="list"
        aria-controls={`${base}-list`}
        aria-expanded
        aria-label={title}
        className="ui-focus min-h-ui-control w-full rounded-ui border border-control bg-bg px-ui-control-x text-ui text-text placeholder:text-ink-600"
        onChange={e => onText(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={only === 'project' ? 'Name of a project' : 'A command, page, project, value or part of the site'}
        ref={field}
        role="combobox"
        type="text"
        value={text}
      />
      <div className="mt-3 flex flex-wrap justify-between gap-3 text-ui-small text-ink-600">
        {current && <p>↑ ↓ to choose{!current.disabled && ', Enter to open'}{current.guide && `, ${shiftEnterLabel()} for its explanation`}</p>}
        <p role="status">{rows.length === 0 ? none : text.trim() && count}</p>
      </div>
      <div aria-label={title} className="mt-3 h-[50vh] overflow-y-auto" id={`${base}-list`} role="listbox">
        {KINDS.map(kind => {
          const group = rows.filter(h => h.kind === kind)
          return group.length > 0 && (
            <div aria-label={GROUPS[kind]} key={kind} role="group">
              <p aria-hidden className="pt-3 pb-1 text-ui-small font-semibold text-ink-600">{GROUPS[kind]}</p>
              {group.map(hit => (
                <div
                  aria-disabled={hit.disabled ? true : undefined}
                  aria-selected={hit === current}
                  className={`flex min-h-ui-row cursor-pointer items-center gap-4 border-l-4 px-3 py-1 aria-disabled:cursor-not-allowed aria-disabled:text-off ${hit === current ? 'border-chosen bg-chosen-tint' : 'border-transparent'}`}
                  id={idOf(hit)}
                  key={hit.id}
                  onClick={() => { if (!hit.disabled) onPick(hit) }}
                  // Not "enter": rows that scroll under a resting pointer must not take the choice.
                  onMouseMove={() => { if (usable.includes(hit) && hit !== current) choose(hit) }}
                  role="option"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold">{hit.label}</span>{' '}
                    {hit.detail && <span className="block text-ui-small text-ink-600">{hit.detail}</span>}
                    {hit.disabled && <span className="block text-ui-small">{hit.disabled}</span>}
                  </span>{' '}
                  {hit.note && <span className="flex-none text-ui-small text-ink-600">{hit.note}</span>}
                </div>
              ))}
            </div>
          )
        })}
      </div>
    </Dialog>
  )
}
