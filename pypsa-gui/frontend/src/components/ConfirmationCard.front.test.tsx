// DC review 01a (UX 42): the front's chat cards and activity lines, pinned
// word for word, in the front panel's name ("the cost, reliability and CO₂
// front") and its "Use this design" sense.
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { guidedCardSummary } from './ConfirmationCard'
import { guidedToolPhrase } from './ChatPanel'
import { frontRows } from '../pages/results/front/frontModel'
import { record } from '../pages/results/front/testFixtures'
import { FrontApplyRows, frontApplyRows } from './FrontApplyRows'

describe('front chat card titles', () => {
  it('names the run without claiming a count it does not read', () => {
    for (const args of [{ levels: [0.1, 0.2], co2_caps_t: [null, 1500] }, { levels: [0.1], co2_caps_t: [1500] }, {}]) {
      expect(guidedCardSummary('run_multi_objective_front', args))
        .toBe('Run the cost, reliability and CO₂ front (one calculation per design)')
    }
  })

  it('names the stop', () => {
    expect(guidedCardSummary('abort_multi_objective_front', {}))
      .toBe('Stop the running cost, reliability and CO₂ front')
  })

  it('names the design by its panel label', () => {
    expect(guidedCardSummary('apply_front_point', { source: 'front', index: 2, level: '20', co2_cap: '1,500' }))
      .toBe('Use design #3: set each asset the run sizes to its size in design #3 (one undo step)')
    // The card's label is the panel's for the same row (frontModel's frontRows).
    for (const row of frontRows(record())) {
      expect(guidedCardSummary('apply_front_point', { index: row.index }))
        .toBe(`Use design ${row.label}: set each asset the run sizes to its size in design ${row.label} (one undo step)`)
    }
    expect(guidedCardSummary('apply_front_point', {}))
      .toBe('Use the chosen design: set each asset the run sizes to its size in that design (one undo step)')
  })
})

describe('front activity lines', () => {
  it.each([
    ['run_multi_objective_front', 'start the cost, reliability and CO₂ front'],
    ['abort_multi_objective_front', 'ask the cost, reliability and CO₂ front to stop'],
    ['get_multi_objective_front', 'read the cost, reliability and CO₂ front'],
    ['apply_front_point', 'use a design from the cost, reliability and CO₂ front'],
  ])('%s', (tool, phrase) => {
    expect(guidedToolPhrase(tool)).toBe(phrase)
  })
})

describe('front apply card rows', () => {
  const args = {
    source: 'front', index: 2, expected_revision: 7, level: '20', co2_cap: '1,500',
    cost: 1_200_000, currency: 'EUR', built: ['gas_turbine: 12 MW', 'site:bess: 6 MW', 'h2_tank: not read'],
  }

  it('reads in the panel\'s words, without the bookkeeping args', () => {
    expect(frontApplyRows(args)).toEqual([
      { label: 'Design', value: '#3' },
      { label: 'CO₂ limit (t/yr)', value: '1,500' },
      { label: 'Cost (million €/yr)', value: '1.20' },
      { label: 'Built', value: '12 MW', asset: 'gas_turbine' },
      { label: 'Built', value: '6 MW', asset: 'site:bess' },
      { label: 'Built', value: 'not read', asset: 'h2_tank' },
    ])
  })

  it('carries the row\'s currency and scale, and says a missing cost was not read', () => {
    expect(frontApplyRows({ cost: 45_000, currency: 'USD' })).toEqual([{ label: 'Cost (thousand $/yr)', value: '45.0' }])
    expect(frontApplyRows({ cost: null })).toEqual([{ label: 'Cost (€/yr)', value: 'not read' }])
  })

  it('uses the panel table\'s cost header for the same row', () => {
    const row = frontRows(record())[2]
    const [cost] = frontApplyRows({ cost: row.cost, currency: 'EUR' })
    expect(cost.label).toBe('Cost (million €/yr)')
  })
  it('renders each built asset as name · size, and no source, level or revision row', () => {
    render(<FrontApplyRows args={args} />)
    const text = screen.getByTestId('chat-confirmation-args').textContent ?? ''
    expect(text).toContain('Built: Gas turbine · 12 MW')
    expect(text).not.toMatch(/Source|Level|Expected revision|Index|Co2 cap/)
  })
})
