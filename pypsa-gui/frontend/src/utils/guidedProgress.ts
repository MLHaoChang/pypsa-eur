import type { FlowItem, FlowSectionId } from '../api/flow'
import { countOpen, countWords, isOpenItem } from './flowItems'

export type Step = { id: string; title: string; sections: readonly FlowSectionId[]; optional?: boolean }
export type Seen = Record<string, { at: string; inputsHash?: string }>

// The adapter at the flow response boundary supplies this server flag.
const CONFIRMATION_FIELD = 'needsConfirmation'
export type GuidedItem = FlowItem & { [CONFIRMATION_FIELD]?: boolean }

export type StepStatus = 'missing' | 'toConfirm' | 'unseen' | 'seenWithAssumed' | 'done' | 'notNeeded'
export type StepState = Step & {
  state: StepStatus
  /** A visit is still recorded even while a blocker or confirmation takes precedence. */
  looked: boolean
  missing: number
  toConfirm: number
  assumed: number
  firstItem: GuidedItem | null
}
type StepStateList = readonly StepState[] & { readonly unplaced: readonly GuidedItem[] }
export type StepStates = StepState[] & { readonly unplaced: readonly GuidedItem[] }

const owns = (object: object, key: string) => Object.prototype.hasOwnProperty.call(object, key)

function openTotal(items: GuidedItem[]): number {
  const { todo, check } = countOpen(items)
  return todo + check
}

/**
 * Preserve step order and apply this precedence: missing, toConfirm, unseen,
 * seenWithAssumed, done, notNeeded. An optional step with no visit, no open
 * work and no assumptions is not needed, so is never classified as unseen.
 * Assumptions are counts supplied by the caller for each step ID. Items that
 * have no mapped section are exposed separately on the returned array.
 */
export function stepStates(
  steps: readonly Step[], items: readonly GuidedItem[], seen: Readonly<Seen>,
  assumedByStep: Readonly<Partial<Record<string, number>>> = {},
): StepStates {
  const ids = new Set<string>()
  const owners = new Map<FlowSectionId, Step>()
  for (const step of steps) {
    if (ids.has(step.id)) throw new Error(`Duplicate step ID “${step.id}”.`)
    ids.add(step.id)
    for (const section of step.sections) {
      const previous = owners.get(section)
      if (previous && previous !== step) {
        throw new Error(`Section “${section}” belongs to both “${previous.title}” and “${step.title}”.`)
      }
      owners.set(section, step)
    }
  }

  for (const id of Object.keys(assumedByStep)) {
    if (!ids.has(id)) throw new Error(`Unknown assumption step “${id}”.`)
  }

  const assigned = new Map<Step, GuidedItem[]>()
  const unplaced: GuidedItem[] = []
  for (const item of items) {
    const step = owners.get(item.target.section)
    if (!step) unplaced.push(item)
    else if (isOpenItem(item)) {
      const group = assigned.get(step)
      if (group) group.push(item)
      else assigned.set(step, [item])
    }
  }

  const states = steps.map((step): StepState => {
    const open = assigned.get(step) ?? []
    const blockers = open.filter(item => item.blocking)
    const confirmations = open.filter(item => !item.blocking && item[CONFIRMATION_FIELD] === true)
    const missing = openTotal(blockers)
    const toConfirm = openTotal(confirmations)
    const assumed = owns(assumedByStep, step.id) ? assumedByStep[step.id] ?? 0 : 0
    const looked = owns(seen, step.id)
    const needed = !step.optional || looked || assumed > 0 || open.length > 0
    const state = missing > 0 ? 'missing'
      : toConfirm > 0 ? 'toConfirm'
      : !looked && needed ? 'unseen'
      : looked && assumed > 0 ? 'seenWithAssumed'
      : looked ? 'done'
      : 'notNeeded'

    return {
      ...step, state, looked, missing, toConfirm, assumed,
      firstItem: blockers[0] ?? confirmations[0] ?? open[0] ?? null,
    }
  })

  return Object.defineProperty(states, 'unplaced', { value: unplaced, enumerable: true }) as StepStates
}

function unplacedBlockers(states: StepStateList): GuidedItem[] {
  if (!Array.isArray(states.unplaced)) throw new TypeError('Missing unplaced findings from stepStates')
  return states.unplaced.filter(item => item.blocking && isOpenItem(item))
}

/** Unplaced blockers are reported by their original section ID. */
export function canCalculate(states: StepStateList): { ok: boolean; blockedBy: { step: string; items: number }[] } {
  const blockedBy = states.filter(step => step.state === 'missing')
    .map(step => ({ step: step.id, items: step.missing }))
  const unplacedBySection = new Map<FlowSectionId, number>()
  for (const item of unplacedBlockers(states)) {
    const section = item.target.section
    unplacedBySection.set(section, (unplacedBySection.get(section) ?? 0) + 1)
  }
  for (const [step, items] of unplacedBySection) blockedBy.push({ step, items })
  return { ok: blockedBy.length === 0, blockedBy }
}

export function unseenSteps(states: readonly StepState[]): StepState[] {
  return states.filter(step => step.state === 'unseen')
}

export function acceptTemplateValues(seen: Readonly<Seen>, stepIds: Iterable<string>, now: string): Seen {
  const next = { ...seen }
  for (const id of stepIds) {
    if (!owns(next, id)) Object.defineProperty(next, id, {
      value: { at: now }, enumerable: true, configurable: true, writable: true,
    })
  }
  return next
}

const priorities = ['missing', 'toConfirm', 'unseen'] as const

/** Search after the current step, wrapping once. Reuse the current step only
 *  when it is the sole unfinished step. */
export function nextStep(states: readonly StepState[], current: string | null | undefined): string | null {
  const index = states.findIndex(step => step.id === current)
  const after = index < 0 ? states : [...states.slice(index + 1), ...states.slice(0, index)]
  for (const state of priorities) {
    const next = after.find(step => step.state === state)
    if (next) return next.id
  }
  const active = states[index]
  return active && priorities.some(state => state === active.state) ? active.id : null
}

export function summary(states: StepStateList) {
  let looked = 0
  let total = 0
  let missing = openTotal(unplacedBlockers(states))
  let toConfirm = openTotal(states.unplaced.filter(item =>
    !item.blocking && item[CONFIRMATION_FIELD] === true && isOpenItem(item),
  ))
  let assumed = 0
  for (const step of states) {
    if (step.state !== 'notNeeded') total++
    if (step.looked) looked++
    missing += step.missing
    toConfirm += step.toConfirm
    assumed += step.assumed
  }
  const findings = countWords({ todo: missing, check: toConfirm }).replace('to do', 'missing').replace('to check', 'to confirm')
  const words = [`${looked} of ${total} looked at`, findings, assumed > 0 ? `${assumed} assumed` : '']
    .filter(Boolean).join(' · ')
  return { looked, total, missing, toConfirm, assumed, words }
}

/** Invalidate explicitly changed sections or a step whose supplied hash differs
 *  from its recorded hash. Missing hashes leave the visit intact. */
export function invalidate(
  seen: Readonly<Seen>, changedSections: Iterable<FlowSectionId>, steps: readonly Step[],
  currentInputsHashes: Readonly<Partial<Record<string, string>>> = {},
): Seen {
  const changed = new Set(changedSections)
  const next = { ...seen }
  for (const step of steps) {
    const before = owns(seen, step.id) ? seen[step.id].inputsHash : undefined
    const after = owns(currentInputsHashes, step.id) ? currentInputsHashes[step.id] : undefined
    const hashChanged = before !== undefined && after !== undefined && before !== after
    if (hashChanged || step.sections.some(section => changed.has(section))) delete next[step.id]
  }
  return next
}
