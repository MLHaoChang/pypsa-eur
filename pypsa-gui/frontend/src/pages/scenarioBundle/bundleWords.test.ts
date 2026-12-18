// DC chain 31 PR B, UX (41) conditions 1, 2, 7 and GK B (83) Q4: plain words
// for every run status, step status and error kind; no raw key on screen.
import { describe, expect, it } from 'vitest'
import {
  memberWords, overridesProblemWords, stageWords,
  costWords, errorKindWords, failureBanner, failureRow, fromPercent, labelled, planningOutOfDate,
  reasonWords, runWords, skippedSentence, stepWords, toPercent,
} from './bundleWords'
import { RUN_STATUSES, STEP_STATUSES, type BundleFork } from '../../api/scenarioBundle'

const fork = (slot: number, name: string) => ({ slot, name } as BundleFork)
const FORKS = [fork(1, 'Mild'), fork(2, 'High load'), fork(3, 'Dear fuel')]

describe('status words', () => {
  it('names every run status the server writes, aborted its own chip', () => {
    expect(RUN_STATUSES.map(s => runWords(s).text)).toEqual([
      'Waiting to start', 'Running', 'Done', 'Finished, not all futures', 'Failed', 'Interrupted', 'Stopped',
    ])
    expect(runWords('aborted').tone).toBe('bad')
    expect(runWords('done_with_failures').tone).toBe('warn')
    expect(runWords('done').tone).toBe('ok')
  })
  it('never reads an unknown status as done, nor shows its key', () => {
    expect(runWords('cancelled')).toEqual({ text: 'Status not recognised', tone: 'neutral', known: false })
    expect(runWords('toString').known).toBe(false)
    expect(stepWords('weird')).toBe('status not recognised')
    expect(stepWords(null)).toBe('status not recognised')
  })
  it('names every step status', () => {
    expect(STEP_STATUSES.map(stepWords)).toEqual(['waiting', 'running', 'done', 'failed', 'stopped'])
  })
  it('maps each error kind to words and an unknown one to words too', () => {
    expect(errorKindWords('fork_deleted')).toBe('its copy was deleted')
    expect(errorKindWords('some_new_kind')).toBe('it did not finish')
  })
})

describe('done_with_failures', () => {
  const run = {
    run_id: 'r1', status: 'done_with_failures',
    failed: [
      { slot: 2, status: 'failed', error_kind: null, reason: 'the fork stopped on an internal error' },
      { slot: 3, status: 'failed', error_kind: 'fork_deleted', reason: "the fork 'x' was deleted" },
    ],
  }
  it('names the futures, not numbers', () => {
    expect(failureBanner(run, FORKS)).toBe('2 of 3 futures did not finish: High load, Dear fuel')
  })
  it('reads each row as name · status word · plain reason', () => {
    expect(failureRow(run.failed[0], FORKS)).toBe('High load · failed · the fork stopped on an internal error')
    expect(failureRow(run.failed[1], FORKS)).toBe('Dear fuel · failed · its copy was deleted')
  })
  it('has no banner for any other status', () => {
    expect(failureBanner({ ...run, status: 'done' }, FORKS)).toBeNull()
  })
})

describe('sentences', () => {
  it('names skipped stages in one sentence with a colon', () => {
    expect(skippedSentence(['Load and load-side BESS', 'Time base', 'Reliability (RAM)'])).toBe(
      'Judged on capacity planning: load and load-side battery, time base and reliability (RAM) not run yet.')
    expect(skippedSentence(['Time base'])).toBe('Judged on capacity planning: time base not run yet.')
    expect(skippedSentence([])).toBeNull()
  })
  it('opens a refusal with the field label, never the key', () => {
    expect(labelled("override 'load_growth' must be between 0.5 and 3.0")).toBe(
      'override Load growth (×) must be between 0.5 and 3.0')
    expect(labelled('availability_target: not finite')).toBe('Availability target (%): not finite')
  })
  it('reads the cause first, capitalised', () => {
    expect(reasonWords('no lifecycle cost: the planning stage is out of date')).toBe('The planning stage is out of date')
    expect(reasonWords(null)).toBe('No lifecycle cost')
    expect(reasonWords('no lifecycle cost: this future is failed in the current run')).toBe('This future did not finish in the current run.')
    expect(reasonWords('no lifecycle cost: this future is stopped in the current run')).toBe('This future did not finish in the current run.')
    expect(reasonWords('no lifecycle cost: this future is running in the current run')).toBe('This future has not finished yet in the current run.')
  })
  it('writes money sign first, one notation', () => {
    expect(costWords(1_234_000)).toBe('€1.2 m')
    expect(costWords(-350_000)).toBe('-€350 k')
  })
  it('reads a stale planning stage as out of date', () => {
    expect(planningOutOfDate([{ stage: 'planning', label: 'Capacity planning', status: 'out_of_date', freshness: 'stale' }])).toBe(true)
    expect(planningOutOfDate([{ stage: 'planning', label: 'Capacity planning', status: 'done', freshness: 'fresh' }])).toBe(false)
  })
  it('shows availability as a percentage and sends a fraction', () => {
    expect(toPercent(0.99)).toBe(99)
    expect(toPercent(0.999999)).toBe(99.9999)
    expect(fromPercent(99.5)).toBe(0.995)
  })
})

describe('display words', () => {
  it('names stages and members in words, an unknown one as itself', () => {
    expect(stageWords('Load and load-side BESS')).toBe('load and load-side battery')
    expect(stageWords('New stage')).toBe('new stage')
    expect(['best', 'average', 'worst', 'odd'].map(memberWords)).toEqual(['Best case', 'Average case', 'Worst case', 'odd'])
  })
})

describe('a stored overrides problem', () => {
  it('opens with the field label', () => {
    expect(overridesProblemWords('the scenario overrides cannot be read: load_growth must be between 0.5 and 3, not 7'))
      .toBe('Load growth (×): 7 is outside 0.5 to 3. Change it and save.')
    expect(overridesProblemWords("the scenario overrides cannot be read: fuel_price must be a finite number; stress_member 'x' is not a member of the stress bundle (best, average)"))
      .toBe('Fuel price (×): it must be a number. Stress member: “x” is not one of the stress members. Change them and save.')
    expect(overridesProblemWords("the scenario overrides cannot be read: stress_member 'worst' is not a member of the stress bundle (best)"))
      .toBe('Stress member: “Worst case” is not one of the stress members. Change it and save.')
  })
  it('reads one plain sentence when no single field is named', () => {
    expect(overridesProblemWords('the scenario overrides cannot be read: the overrides must be an object'))
      .toBe('The stored settings of this future cannot be read.')
    expect(overridesProblemWords('scenario_overrides is not valid JSON')).toBe('The stored settings of this future cannot be read.')
  })
})
