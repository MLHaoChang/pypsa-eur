import { describe, expect, it } from 'vitest'
import type { FlowSectionId } from '../api/flow'
import {
  acceptTemplateValues, canCalculate, invalidate, nextStep, stepStates, summary, unseenSteps,
  type GuidedItem, type Seen, type Step,
} from './guidedProgress'

const at = '2028-02-10T12:00:00Z'
const later = '2028-02-11T12:00:00Z'

function step(id: string, sections: readonly FlowSectionId[] = [], optional?: boolean): Step {
  return { id, title: `Step ${id}`, sections, optional }
}

function item(section: FlowSectionId, code: string, options: Partial<GuidedItem> = {}): GuidedItem {
  return {
    code, severity: 'warning', message: `Example ${code}`, source: 'validation',
    target: { section, panel: null, component: null, entity: null, field: null },
    blocking: false, acknowledged: false, card: null, in_scope: true, ...options,
  }
}

describe('Guided step states', () => {
  it('gives missing priority over confirmations, unseen state and assumptions', () => {
    const steps = [step('site', ['connection']), step('loads', ['loads'])]
    const missing = item('connection', 'required', { blocking: true, severity: 'error' })
    const confirm = item('connection', 'confirm', { needsConfirmation: true })
    const states = stepStates(steps, [confirm, missing], { site: { at, inputsHash: 'v1' } }, { site: 3, loads: 2 })
    expect(states.map(state => ({
      id: state.id, state: state.state, looked: state.looked, assumed: state.assumed,
      missing: state.missing, confirm: state.toConfirm, item: state.firstItem,
    }))).toEqual([
      { id: 'site', state: 'missing', looked: true, assumed: 3, missing: 1, confirm: 1, item: missing },
      { id: 'loads', state: 'unseen', looked: false, assumed: 2, missing: 0, confirm: 0, item: null },
    ])
    expect(stepStates(steps, [confirm], {}, { site: 3 })[0].state).toBe('toConfirm')
    expect(stepStates(steps, [], { site: { at } }, { site: 3 })[0].state).toBe('seenWithAssumed')
    expect(stepStates(steps, [], {}, { site: 3 })[0].state).toBe('unseen')
    expect(stepStates(steps, [], { site: { at } })[0].state).toBe('done')
  })

  it('ignores acknowledged, out-of-scope and informational items', () => {
    const warnings = [
      item('connection', 'already checked', { acknowledged: true, needsConfirmation: true }),
      item('connection', 'out of scope', { blocking: true, in_scope: false, severity: 'error' }),
      item('connection', 'information', { needsConfirmation: true, severity: 'info' }),
    ]
    const [state] = stepStates([step('connection', ['connection'])], warnings, { connection: { at } })
    expect(state).toMatchObject({ state: 'done', missing: 0, toConfirm: 0, firstItem: null })
  })

  it('never makes display errors or ordinary warnings block a calculation', () => {
    const displayError = item('assets', 'display error', { severity: 'error' })
    const warning = item('assets', 'ordinary warning')
    const states = stepStates([step('build', ['assets']), step('loads', ['loads'])], [displayError, warning], {}, { loads: 4 })
    expect(states[0]).toMatchObject({ state: 'unseen', missing: 0, toConfirm: 0, firstItem: displayError })
    expect(canCalculate(states)).toEqual({ ok: true, blockedBy: [] })
  })

  it('retains blockers in a structured clone and rejects copies missing the findings', () => {
    const states = stepStates([step('site', ['project'])], [
      item('commercial', 'price', { blocking: true }),
    ], {})
    expect(canCalculate(structuredClone(states)).ok).toBe(false)
    for (const copy of [[...states], states.filter(() => true)]) {
      // @ts-expect-error A plain array has lost the unplaced findings.
      expect(() => canCalculate(copy)).toThrow(/unplaced/i)
      // @ts-expect-error Summary needs the same complete input.
      expect(() => summary(copy)).toThrow(/unplaced/i)
    }
  })

  it('counts open unplaced confirmations and gives blockers precedence', () => {
    const states = stepStates([step('site', ['project'])], [
      item('commercial', 'price', { blocking: true, needsConfirmation: true }),
      item('assets', 'cost', { needsConfirmation: true }),
      item('assets', 'accepted', { needsConfirmation: true, acknowledged: true }),
      item('project', 'both', { needsConfirmation: true, blocking: true }),
    ], {})
    expect(summary(states)).toMatchObject({ missing: 2, toConfirm: 1 })
    expect(summary(states).words).toContain('1 to confirm')
  })

  it('treats a plain warning on an optional step as unseen without blocking', () => {
    const states = stepStates([step('site', ['project'], true)], [item('project', 'warning')], {})
    expect(states[0].state).toBe('unseen')
    expect(canCalculate(states).ok).toBe(true)
  })

  it('keeps all unplaced items and the exact supplied assumed total between steps', () => {
    const steps = [step('site', ['connection', 'project']), step('energy', ['carriers', 'loads'])]
    const placed = item('loads', 'load')
    const unplaced = [
      item('commercial', 'missing price', { blocking: true }),
      item('commercial', 'missing tariff', { blocking: true }),
      item('readiness', 'snoozed', { acknowledged: true, blocking: true }),
      item('profiles', 'out of scope', { in_scope: false, blocking: true }),
      item('assets', 'information', { severity: 'info', blocking: true }),
    ]
    const states = stepStates(steps, [placed, ...unplaced], {}, { site: 5, energy: 7 })
    expect(states.unplaced).toEqual(unplaced)
    expect(summary(states)).toMatchObject({ assumed: 12, missing: 2 })
    expect(canCalculate(states)).toEqual({ ok: false, blockedBy: [{ step: 'commercial', items: 2 }] })
  })

  it('names both destinations for an overlapping section', () => {
    expect(() => stepStates([step('site', ['connection']), step('technical', ['connection'])], [], {}))
      .toThrow('connection')
    expect(() => stepStates([step('site', ['connection']), step('technical', ['connection'])], [], {}))
      .toThrow(/Step site.*Step technical/)
  })

  it('rejects duplicate step IDs and assumption keys without a step', () => {
    expect(() => stepStates([step('site', ['connection']), step('site', ['project'])], [], {}, { site: 3 }))
      .toThrow(/Duplicate step ID.*site/)
    expect(() => stepStates([step('site', ['connection'])], [], {}, { site: 1, typo: 3 }))
      .toThrow(/Unknown assumption step.*typo/)
  })

  it('handles empty and optional paths without blocking or inflating totals', () => {
    const none = stepStates([], [item('project', 'unplaced')], {})
    expect(none).toHaveLength(0)
    expect(none.unplaced).toHaveLength(1)
    expect(summary(none)).toEqual({ looked: 0, total: 0, missing: 0, toConfirm: 0, assumed: 0, words: '0 of 0 looked at' })
    expect(nextStep(none, undefined)).toBeNull()
    const optional = stepStates([step('outages', ['assets'], true), step('prices', ['commercial'], true)], [], {})
    expect(optional.map(state => state.state)).toEqual(['notNeeded', 'notNeeded'])
    expect(unseenSteps(optional)).toEqual([])
    expect(summary(optional).total).toBe(0)
    expect(canCalculate(optional).ok).toBe(true)
    expect(nextStep(optional, undefined)).toBeNull()
    expect(stepStates([step('prices', ['commercial'], true)], [], {}, { prices: 1 })[0].state).toBe('unseen')
    expect(stepStates([step('prices', ['commercial'], true)], [item('commercial', 'required', { blocking: true })], {})[0].state).toBe('missing')
  })
})

describe('calculating and navigation', () => {
  it('checks fourteen steps, nine seen and two known blockers by hand', () => {
    const steps = Array.from({ length: 14 }, (_, index) => step(String(index + 1),
      index === 2 ? ['connection'] : index === 10 ? ['assets'] : [],
    ))
    const seen: Seen = Object.fromEntries(steps.slice(0, 9).map(step => [step.id, { at }]))
    const states = stepStates(steps, [
      item('connection', 'site input', { blocking: true, severity: 'error' }),
      item('assets', 'equipment input', { blocking: true, severity: 'error' }),
    ], seen, { 3: 9, 9: 17, 11: 5 })
    expect(canCalculate(states)).toEqual({ ok: false, blockedBy: [{ step: '3', items: 1 }, { step: '11', items: 1 }] })
    expect(nextStep(states, '4')).toBe('11')
    expect(nextStep(states, '11')).toBe('3')
    expect(summary(states)).toEqual({
      looked: 9, total: 14, missing: 2, toConfirm: 0, assumed: 31,
      words: '9 of 14 looked at · 2 missing · 31 assumed',
    })
  })

  it('wraps once and prioritizes confirmation over unseen steps without blocking them', () => {
    const steps = [step('first', ['project']), step('second', ['loads']), step('third', ['assets'])]
    const states = stepStates(steps, [item('project', 'confirm first', { needsConfirmation: true })], {})
    expect(nextStep(states, 'third')).toBe('first')
    expect(nextStep(states, 'first')).toBe('second')
    expect(nextStep(states, 'unknown')).toBe('first')
    expect(canCalculate(states)).toEqual({ ok: true, blockedBy: [] })
    expect(summary(states).toConfirm).toBe(1)
  })

  it('sends the user back to the current step only when it is the sole unfinished one', () => {
    const states = stepStates([step('only', ['assets'])], [item('assets', 'check', { needsConfirmation: true })], {})
    expect(nextStep(states, 'only')).toBe('only')
  })
})

describe('seen data', () => {
  it('marks the unseen steps when accepting template values, retaining existing marks and hashes', () => {
    const steps = [step('site', ['project']), step('loads', ['loads']), step('optional', ['commercial'], true)]
    const seen: Seen = Object.freeze({ site: Object.freeze({ at, inputsHash: 'original' }) })
    const unseen = unseenSteps(stepStates(steps, [], seen, { loads: 3 }))
    expect(unseen.map(state => state.id)).toEqual(['loads'])
    const accepted = acceptTemplateValues(seen, [...unseen.map(state => state.id), 'site'], later)
    expect(accepted).toEqual({ site: { at, inputsHash: 'original' }, loads: { at: later } })
    expect(accepted).not.toBe(seen)
    expect(seen).toEqual({ site: { at, inputsHash: 'original' } })
    expect(stepStates(steps, [], accepted, { loads: 3 })[1].state).toBe('seenWithAssumed')
  })

  it('invalidates only marks attached to changed sections after comparison by the caller', () => {
    const steps = Object.freeze([
      Object.freeze(step('site', Object.freeze(['project', 'connection']))),
      Object.freeze(step('loads', Object.freeze(['loads']))),
    ])
    const seen: Seen = Object.freeze({ site: Object.freeze({ at, inputsHash: 'site-v1' }), loads: { at, inputsHash: 'loads-v1' }, earlier: { at } })
    const next = invalidate(seen, new Set<FlowSectionId>(['connection']), steps)
    expect(next).toEqual({ loads: { at, inputsHash: 'loads-v1' }, earlier: { at } })
    expect(seen.site.inputsHash).toBe('site-v1')
    expect(stepStates(steps, [], next)[0].state).toBe('unseen')
    expect(invalidate(seen, [], steps)).toEqual(seen)
  })

  it('keeps matching and unavailable hashes and invalidates changed hashes', () => {
    const steps = [step('site'), step('year'), step('loads'), step('assets'), step('commercial')]
    const seen: Seen = {
      site: { at, inputsHash: 'same' }, year: { at, inputsHash: 'old' },
      loads: { at, inputsHash: 'unknown' }, assets: { at },
    }
    expect(invalidate(seen, [], steps, { site: 'same', year: 'new', assets: 'first' }))
      .toEqual({ site: seen.site, loads: seen.loads, assets: seen.assets })
    expect(seen.year.inputsHash).toBe('old')
  })

  it('does not mutate any step, item, seen entry or assumptions record', () => {
    const steps = Object.freeze([Object.freeze(step('site', Object.freeze(['connection'])))])
    const findings = Object.freeze([Object.freeze(item('connection', 'confirm', { needsConfirmation: true }))])
    const seen = Object.freeze({})
    const assumptions = Object.freeze({ site: 1 })
    expect(stepStates(steps, findings, seen, assumptions)[0].firstItem).toBe(findings[0])
    expect(assumptions).toEqual({ site: 1 })
    expect(seen).toEqual({})
  })
})
