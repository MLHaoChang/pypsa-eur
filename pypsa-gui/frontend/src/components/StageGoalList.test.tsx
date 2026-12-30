// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { EhReferenceDesignReport, EhStage, McGoalVerdict } from '../api/simulation'
import { certificationHeadline } from '../pages/results/EhReferenceDesignPanel'
import { stagesNote } from '../pages/results/assumedData'
import { mcGoalText } from '../pages/results/McPanel'
import { averageLole, readStages, STAGES_UNREADABLE } from '../utils/stageGoal'
import { StageGoalList } from './StageGoalList'

const stage = (period: string, years: number, h: number, verdict: string | null): EhStage =>
  ({ period, years, lole_h_per_year: h, lole_ci_h_per_year: [h, h], verdict })
const stages = [stage('2030', 5, 0, 'pass'), stage('2035', 10, 4.38, 'fail')]

describe('a staged plan against its goal (E4-11)', () => {
  it('lists every period with its years and result', () => {
    render(<StageGoalList stages={stages} worst={stages[1]} goal />)
    expect(screen.getAllByRole('listitem').map(li => li.textContent)).toEqual([
      '2030 (5 years): 0 h/yr [0.00–0.00], goal reached',
      '2035 (10 years): 4.38 h/yr [4.38–4.38], goal not reached (worst)',
    ])
  })

  it('says under the list whose hours it shows, only when the study does', () => {
    const note = stagesNote({ assumed_ranges: { stages_note: 'These hours are for the bad case.' } })
    const { rerender } = render(<StageGoalList stages={stages} worst={stages[1]} goal note={note} />)
    expect(screen.getByTestId('stage-goal-note').textContent).toBe('These hours are for the bad case.')
    rerender(<StageGoalList stages={stages} worst={stages[1]} goal note={stagesNote({ assumed_ranges: { stages_note: 5 } })} />)
    expect(screen.queryByTestId('stage-goal-note')).toBeNull()
  })

  it('never rounds a small shortfall to zero, and says when a period was not judged', () => {
    const small = { ...stage('2030', 1, 0.004, null), lole_ci_h_per_year: [0, 0.008] as [number, number] }
    render(<StageGoalList stages={[small]} worst={small} goal />)
    expect(screen.getByRole('listitem').textContent)
      .toBe('2030 (1 year): under 0.01 h/yr [0.00–under 0.01], not checked (worst)')
  })

  it('shows a missed period\'s range without an upper end, and only there (E4-32)', () => {
    const open = (s: EhStage, low: number): EhStage => ({ ...s, lole_ci_h_per_year: [low, null] })
    const missed = open(stages[1], 3.5)
    const { rerender } = render(<StageGoalList stages={[stages[0], missed]} worst={missed} goal />)
    expect(screen.getAllByRole('listitem')[1].textContent).toBe('2035 (10 years): 4.38 h/yr (above 3.50), goal not reached (worst)')
    const tiny = open(stage('2035', 1, 0.004, 'fail'), 0.0031)
    rerender(<StageGoalList stages={[tiny]} worst={tiny} goal />)
    expect(screen.getByRole('listitem').textContent).toContain('(above 0.0031)')
    for (const word of ['pass', null]) expect(readStages([open(stage('2035', 1, 4, word), 3)], { period: '2035' })).toBeNull()
    expect(readStages([open(stage('2035', 1, 4, 'inconclusive'), 3)], { period: '2035' })).not.toBeNull()
  })

  it('gives the study\'s own reason for an undecided period', () => {
    const undecided = 'Reliability goal not decided: in the 2035 period, after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.'
    expect(mcGoalText({ target_lole_h: 3, target_source: 'stored', verdict: 'not_confident', confident: false, settle_draws: null,
      settle_reason: null, stages, worst_stage: stages[1], undecided })).toBe(undecided)
  })

  it('names at most five missed periods', () => {
    const many = [2030, 2035, 2040, 2045, 2050, 2055, 2060].map(y => stage(String(y), 5, y - 2025, 'miss'))
    const goal = { target_lole_h: 3, target_source: 'stored', verdict: 'miss', confident: false, settle_draws: null,
      settle_reason: null, worst_stage: stage('2060', 5, 35, 'miss') } as const
    expect(mcGoalText({ ...goal, stages: many }))
      .toBe('Reliability goal not reached in 2030, 2035, 2040, 2045, 2050 and 2 more, worst in 2060: 35 h/yr. The goal is 3 h/yr in every period.')
    expect(mcGoalText({ ...goal, stages: many.slice(5) }))
      .toBe('Reliability goal not reached in 2055 and 2060, worst in 2060: 35 h/yr. The goal is 3 h/yr in every period.')
  })

  const good = { ...stages[0] }
  it.each([
    ['not a list', 'x', good], ['an entry that is not a record', [good, null], good],
    ['no name', [{ ...good, period: undefined }], good], ['a name that is an object', [{ ...good, period: {} }], good],
    ['no years', [{ ...good, years: 0 }], good], ['hours as text', [{ ...good, lole_h_per_year: '1' }], good],
    ['one end of the range', [{ ...good, lole_ci_h_per_year: [0] }], good],
    ['endless range', [{ ...good, lole_ci_h_per_year: [0, Infinity] }], good],
    ['no worst period', [good], null], ['a worst period that is not listed', [good], { period: '2050' }],
  ])('judges nothing when a stored period cannot be read: %s', (_name, bad, worst) => {
    render(<StageGoalList stages={bad} worst={worst} goal />)
    expect(screen.queryByTestId('stage-goal-list')).toBeNull()
    expect(screen.getByTestId('stage-goal-unreadable').textContent).toBe(STAGES_UNREADABLE)
    const payload = { lole_h_per_year: 1, mc_lole_h: 1, horizon_years: 15, verdict: 'pass', stages: bad, worst_stage: worst }
    const report = { mc_lole_h: 1, sections: { certification: { payload } } } as unknown as EhReferenceDesignReport
    expect(certificationHeadline(report)).toBeNull()
    expect(averageLole(report)).toBeNull()
  })

  it('keeps the average of a plan with one period', () => {
    const report = { mc_lole_h: 1, sections: { certification: { payload: { mc_lole_h: 1 } } } } as unknown as EhReferenceDesignReport
    expect(averageLole(report)).toBe(1)
    expect(averageLole({ mc_lole_h: 2 } as EhReferenceDesignReport)).toBe(2)
  })

  it('shows nothing for a plan with one period', () => {
    render(<StageGoalList stages={null} worst={null} goal />)
    expect(screen.queryByTestId('stage-goal-list')).toBeNull()
  })

  it('takes the headline figures from the worst period, not the average', () => {
    const payload = { lole_h_per_year: 2.92, horizon_years: 15, lole_ci: [43.8, 43.8], verdict: 'fail',
      target_lole_h: 3, stages, worst_stage: stages[1] }
    const report = { sections: { certification: { payload } } } as unknown as EhReferenceDesignReport
    expect(certificationHeadline(report)).toMatchObject({ perYear: 4.38, period: '2035', ci: [4.38, 4.38] })
  })

  it('names the period in the Monte Carlo verdict', () => {
    const goal: McGoalVerdict = { target_lole_h: 3, target_source: 'stored', verdict: 'miss', confident: false,
      settle_draws: null, settle_reason: null, stages: [stages[0], { ...stages[1], verdict: 'miss' }], worst_stage: stages[1] }
    expect(mcGoalText(goal)).toBe('Reliability goal not reached in 2035: 4.38 h/yr. The goal is 3 h/yr in every period.')
    // E4-43: a reached goal names what it rests on, with several periods as with one.
    const reached: McGoalVerdict = { ...goal, verdict: 'pass', confident: true, worst_stage: stage('2035', 10, 2.1, 'pass') }
    expect(mcGoalText({ ...reached, holds: 'if the fuel lasts through every outage' }))
      .toBe('Reliability goal reached in every period, if the fuel lasts through every outage. The highest is 2035: 2.1 h/yr. The goal is 3 h/yr in every period.')
    expect(mcGoalText(reached)).toBe('Reliability goal reached in every period. The highest is 2035: 2.1 h/yr. The goal is 3 h/yr in every period.')
  })

  it.each([
    ['a period listed twice', [stages[0], stages[1], stages[1]]],
    ['an interval the wrong way round', [stages[0], { ...stages[1], lole_ci_h_per_year: [5, 4] }]],
    ['a word it does not know', [stages[0], { ...stages[1], verdict: 'certified' }]],
    ['a name that is half a character', [{ ...stages[0], period: '20\ud800' }, stages[1]]],
    ['a negative bound', [stages[0], { ...stages[1], critical_pocket_bound_h_per_year: -1 }]],
  ])('reads no period of a study with %s, as the server does', (_name, damaged) => {
    expect(readStages(damaged, stages[1])).toBeNull()
  })
})
