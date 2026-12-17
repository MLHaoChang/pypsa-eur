// The short journey reports the steps it leaves to the full run (template-e2e 43); the full run skips none.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
// @ts-expect-error plain .mjs script module with no types
import { SHORT_MODE_SKIPS, isShortSkip, shortSkipReason } from '../../../scripts/template-journeys-skips.mjs'

const JOURNEY = readFileSync(resolve(__dirname, '../../../scripts/template-journeys.mjs'), 'utf8')

describe('journey mode skips', () => {
  it('short mode skips exactly the listed steps, each with a reason', () => {
    for (const k of SHORT_MODE_SKIPS) {
      expect(isShortSkip('short', k.what)).toBe(true)
      expect(shortSkipReason(k.what)).toMatch(/^short mode: /)
    }
  })
  it('full mode skips nothing', () => {
    for (const k of SHORT_MODE_SKIPS) expect(isShortSkip('full', k.what)).toBe(false)
  })
  it('an unknown step is never skipped', () => {
    expect(isShortSkip('short', 'some other step')).toBe(false)
    expect(shortSkipReason('some other step')).toBeUndefined()
  })
  it('every listed step is a gate in the journey: gated by isShortSkip and recorded with L.skip', () => {
    expect(SHORT_MODE_SKIPS.length).toBeGreaterThan(0)
    const constants = [...readFileSync(resolve(__dirname, '../../../scripts/template-journeys-skips.mjs'), 'utf8')
      .matchAll(/export const (STEP_\w+) =/g)].map(m => m[1])
    expect(constants).toHaveLength(SHORT_MODE_SKIPS.length)
    for (const c of constants) {
      expect(JOURNEY).toMatch(new RegExp(`isShortSkip\\(mode, ${c}\\)\\) L\\.skip\\(ctx, ${c}, shortSkipReason\\(${c}\\)\\)`))
      expect(JOURNEY).toMatch(new RegExp(`!isShortSkip\\(mode, ${c}\\)`))
    }
  })
})
