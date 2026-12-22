// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { EhReferenceDesignReport, EhStage, McGoalVerdict } from '../api/simulation'
import { certificationHeadline } from '../pages/results/EhReferenceDesignPanel'
import { mcGoalText } from '../pages/results/McPanel'
import { StageGoalList } from './StageGoalList'

const stage = (period: string, years: number, h: number, verdict: string | null): EhStage =>
  ({ period, years, lole_h_per_year: h, lole_ci_h_per_year: [h, h], verdict })
const stages = [stage('2030', 5, 0, 'pass'), stage('2035', 10, 4.38, 'fail')]

describe('a staged plan against its goal (E4-11)', () => {
  it('lists every period with its years and result', () => {
    render(<StageGoalList stages={stages} worst="2035" goal />)
    expect(screen.getAllByRole('listitem').map(li => li.textContent)).toEqual([
      '2030 (5 years): 0 h/yr [0.00–0.00], goal reached',
      '2035 (10 years): 4.38 h/yr [4.38–4.38], goal missed (worst)',
    ])
  })

  it('never rounds a small shortfall to zero, and says when a period was not judged', () => {
    render(<StageGoalList stages={[stage('2030', 1, 0.004, null)]} worst="2030" goal />)
    expect(screen.getByRole('listitem').textContent)
      .toBe('2030 (1 year): under 0.01 h/yr [0.00–0.00], not checked (worst)')
  })

  it('names at most five missed periods', () => {
    const many = [2030, 2035, 2040, 2045, 2050, 2055, 2060].map(y => stage(String(y), 5, y - 2025, 'miss'))
    const goal = { target_lole_h: 3, target_source: 'stored', verdict: 'miss', confident: false, settle_draws: null,
      settle_reason: null, worst_stage: stage('2060', 5, 35, 'miss') } as const
    expect(mcGoalText({ ...goal, stages: many }))
      .toBe('Goal missed in 2030, 2035, 2040, 2045, 2050 and 2 more, worst in 2060: 35 h/yr. The goal is 3 h/yr in every period.')
    expect(mcGoalText({ ...goal, stages: many.slice(5) }))
      .toBe('Goal missed in 2055 and 2060, worst in 2060: 35 h/yr. The goal is 3 h/yr in every period.')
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
    expect(mcGoalText(goal)).toBe('Goal missed in 2035: 4.38 h/yr. The goal is 3 h/yr in every period.')
  })
})
