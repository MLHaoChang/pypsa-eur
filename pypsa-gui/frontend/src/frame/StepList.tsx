// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useRef } from 'react'
import { Check, ChevronDown } from 'lucide-react'
import { Assumed } from '../ui/Assumed'
import type { Step, StepGroup, StepListProps, StepState } from '../ui/contracts'

const ORDER: readonly StepGroup[] = ['site', 'goals', 'calculate']
const ROW = 'ui-focus flex min-h-ui-control w-full cursor-pointer items-center gap-2.5 rounded-ui px-3 py-1 text-left text-ui text-text'

/** Looked at has a tick, any other step an empty ring; the tick has a word for a screen reader. */
function Sign({ done }: { done: boolean }) {
  if (!done) return <span aria-hidden className="size-4.5 flex-none rounded-full border border-control" />
  return (
    <span aria-label="done" className="flex size-4.5 flex-none items-center justify-center rounded-full bg-passed-tint text-passed" role="img">
      <Check aria-hidden className="size-3" strokeWidth={3} />
    </span>
  )
}

function StepButton({ step, state, current, onOpen }: { step: Step; state?: StepState; current: boolean; onOpen: () => void }) {
  return (
    <button aria-current={current ? 'step' : undefined} className={`${ROW} ${current ? 'bg-plain-tint font-semibold' : 'hover:bg-panel'}`} onClick={onOpen} type="button">
      <Sign done={!!state?.lookedAt} />{' '}
      <span className="min-w-0 flex-1">
        {step.name}{' '}
        {state?.fault && <span className="block text-ui-small font-semibold text-failed">{state.fault}</span>}
      </span>{' '}
      <Assumed count={state?.assumed} />
    </button>
  )
}

/** What a closed group still says: a fault inside it is never hidden. */
function summary(steps: readonly Step[], states: StepListProps['states'], done: boolean) {
  const faults = steps.filter(s => states[s.id]?.fault).length
  if (faults) return <span className="font-semibold text-failed">{faults} to correct</span>
  if (done) return 'done'
  return steps.length > 1 ? `${steps.length} steps` : null
}

function Groups({ steps, states, groups, current, onOpen, onToggleGroup }: Omit<StepListProps, 'folded'>) {
  const id = useId()
  return ORDER.map(key => {
    const group = groups[key]
    const own = steps.filter(s => s.group === key)
    if (!own.length) return null
    return (
      <div className="mb-2.5" key={key}>
        <button aria-controls={group.open ? `${id}-${key}` : undefined} aria-expanded={group.open} className={`${ROW} font-semibold`} onClick={() => onToggleGroup(key)} type="button">
          <span className="flex-1">{group.name}</span>{' '}
          {!group.open && <span className="text-ui-small font-normal text-ink-700">{summary(own, states, group.done)}</span>}
        </button>
        {group.open && (
          <ul className="flex flex-col gap-0.5" id={`${id}-${key}`}>
            {own.map(s => <li key={s.id}><StepButton current={s.id === current} onOpen={() => onOpen(s.id)} state={states[s.id]} step={s} /></li>)}
          </ul>
        )}
      </div>
    )
  })
}

/** The steps of the project, or one button that opens them. It counts only its own rows. */
export function StepList({ folded, ...list }: StepListProps) {
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const place = useRef<HTMLDivElement>(null)
  const open = !!folded?.open
  const toggle = folded?.onToggle
  // A click elsewhere closes the menu, also on a spot that takes no focus.
  useEffect(() => {
    if (!open || !toggle) return
    const down = (e: PointerEvent) => { if (!place.current?.contains(e.target as Node)) toggle() }
    document.addEventListener('pointerdown', down, true)
    return () => document.removeEventListener('pointerdown', down, true)
  }, [open, toggle])
  if (!folded) {
    return (
      <nav aria-label="Steps" className="w-ui-steps flex-none overflow-y-auto border-r border-line py-8 pr-3.5 pl-5">
        <Groups {...list} />
      </nav>
    )
  }
  return (
    <div
      className="relative inline-block"
      onBlur={e => { if (folded.open && e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) folded.onToggle() }}
      onKeyDown={e => {
        if (e.key !== 'Escape' || !folded.open) return
        // Only the menu closes, not the page behind it.
        e.stopPropagation()
        folded.onToggle()
        button.current?.focus()
      }}
      ref={place}
    >
      <button
        aria-controls={folded.open ? id : undefined}
        aria-expanded={folded.open}
        className="ui-focus flex min-h-ui-control cursor-pointer items-center gap-2 rounded-ui border border-control bg-bg px-ui-control-x text-ui font-semibold text-text hover:bg-panel"
        onClick={folded.onToggle}
        ref={button}
        type="button"
      >
        {folded.label}
        <ChevronDown aria-hidden className="size-4 flex-none" />
      </button>
      {folded.open && (
        <nav aria-label="Steps" className="absolute top-full left-0 z-40 mt-1.5 max-h-[70vh] w-72 overflow-y-auto rounded-ui-card border border-control bg-bg p-3" id={id}>
          <Groups {...list} />
        </nav>
      )}
    </div>
  )
}
