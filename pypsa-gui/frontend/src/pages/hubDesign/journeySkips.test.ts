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

describe('short data-centre goal', () => {
  it('saves and checks the goal once, as the final step and only on the short data-centre path', () => {
    const source = JOURNEY.match(/if \(mode === 'short' && t\.id === 'eh_datacenter'\) \{([\s\S]*?)\n    \}\n    assert\.equal\(ctx\.problems/)
    expect(source?.[1]).toBeDefined()
    expect(source?.[1].match(/await L\.step\(/g)).toHaveLength(1)
    expect(source?.[1].match(/await L\.saveGoal\(ctx, 'Guided', '2'\)/g)).toHaveLength(1)
    expect(source?.[1]).toContain("await L.waitForGoal(ctx, '2')")
    expect(source?.[1]).not.toContain('runStudy')
  })
  it('keeps the full decision and its second study behind the existing full-mode gate', () => {
    expect(JOURNEY).toMatch(/if \(!isShortSkip\(mode, STEP_DECIDE\)\) \{[\s\S]*?await L\.saveGoal\(ctx, 'Guided', '2'\)[\s\S]*?await runStudy\(ctx, t, 'second run'\)/)
  })
})
