// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Coherence 07 (DC-COH-D3 (a)): Guided section 3, Expert Issues, the Results Summary and the Guided
// results line show one count. One `count` goes through every reader and they tell the same figures.
import { describe, expect, it } from 'vitest'
import { summaryText } from './GridReadinessScorecard'
import { chapterTiles, type ChapterInputs } from '../../pages/hubDesign/chapters'
import { countFixture } from './countFixture'

const COUNT = countFixture({
  before_run: { red_flags: 2, unknown: 1, assumed: 3, pass: 6, pass_after_mitigation: 1, total: 9 },
  after_run: { state: 'ready', pass: 4, judged: 5, without_limit: 1, not_decided: 0, not_checked: 0 },
  text: {
    guided: '2 things to look at · 1 not yet known · 1 pass with the battery or UPS · grid checks after the run: 4 of 5 pass',
    expert: '2 red flags · 1 unknown · 3 assumed · 1 pass with the battery or UPS · grid checks after the run: 4 of 5 pass',
    headline: '6 of 9 grid-readiness checks pass · 2 red flags · grid checks after the run: 4 of 5 pass',
  },
})

describe('one grid-readiness count, every reader', () => {
  it('Guided section 3, Expert Issues and the headline agree on the before-run figures', () => {
    const { red_flags, unknown, pass, total } = COUNT.before_run
    expect(summaryText(COUNT, 'guided')).toContain(`${red_flags} things to look at · ${unknown} not yet known`)
    expect(summaryText(COUNT, 'expert')).toContain(`${red_flags} red flags · ${unknown} unknown`)
    expect(COUNT.text.headline).toContain(`${pass} of ${total} grid-readiness checks pass`)
  })

  it('the Guided results line and every sentence agree on the after-run figures', () => {
    const { pass, judged } = COUNT.after_run
    const tile = chapterTiles({
      investment: { study: null, report: null },
      grid: { campus: { results: { compliance: [{}] }, stale: false } as never, notHub: false, count: COUNT },
      reliability: { hasResults: false, running: false, lole: null, target: null, verdict: null },
      operation: { status: null, gfm: null },
    } as ChapterInputs).find(t => t.id === 'grid_plan')!
    expect(tile.value).toBe(`${pass} of ${judged}`)
    expect(summaryText(COUNT, 'guided')).toContain(`${pass} of ${judged} pass`)
    expect(summaryText(COUNT, 'expert')).toContain(`${pass} of ${judged} pass`)
    expect(COUNT.text.headline).toContain(`${pass} of ${judged} pass`)
  })
})
