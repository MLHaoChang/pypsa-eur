// DC review 01a (UX 42): the front's chat cards and activity lines, pinned
// word for word, in the front panel's name ("the cost, reliability and CO₂
// front") and its "Use this design" sense.
import { describe, expect, it } from 'vitest'
import { guidedCardSummary } from './ConfirmationCard'
import { guidedToolPhrase } from './ChatPanel'

describe('front chat card titles', () => {
  it('names the run with its design count', () => {
    expect(guidedCardSummary('run_multi_objective_front', { levels: [0.1, 0.2], co2_caps_t: [null, 1500] }))
      .toBe('Run the cost, reliability and CO₂ front (4 designs, one calculation each)')
    expect(guidedCardSummary('run_multi_objective_front', { levels: [0.1, 0.2, 0.3] }))
      .toBe('Run the cost, reliability and CO₂ front (3 designs, one calculation each)')
    expect(guidedCardSummary('run_multi_objective_front', {}))
      .toBe('Run the cost, reliability and CO₂ front')
  })

  it('names the stop', () => {
    expect(guidedCardSummary('abort_multi_objective_front', {}))
      .toBe('Stop the running cost, reliability and CO₂ front')
  })

  it('names the design by its panel label', () => {
    expect(guidedCardSummary('apply_front_point', { source: 'front', index: 2, level: '20', co2_cap: '1,500' }))
      .toBe('Use design #3: set each asset the run sizes to its size in design #3 (one undo step)')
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
