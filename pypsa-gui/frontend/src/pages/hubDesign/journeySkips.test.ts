// The short journey reports the steps it leaves to the full run (template-e2e 43); the full run adds none.
import { describe, expect, it } from 'vitest'
// @ts-expect-error plain .mjs script module with no types
import { SHORT_MODE_SKIPS, isShortSkip, recordModeSkips } from '../../../scripts/template-journeys-skips.mjs'

describe('journey mode skips', () => {
  it('short mode records each skip with a reason', () => {
    const ctx = { mode: 'short', skips: [] as { what: string; why: string }[] }
    recordModeSkips(ctx)
    expect(ctx.skips).toEqual(SHORT_MODE_SKIPS)
    expect(ctx.skips.every(k => k.what && k.why)).toBe(true)
  })
  it('full mode records none', () => {
    const ctx = { mode: 'full', skips: [] as unknown[] }
    recordModeSkips(ctx)
    expect(ctx.skips).toEqual([])
  })
  it('skips only the named steps, and only in short mode', () => {
    expect(isShortSkip('short', SHORT_MODE_SKIPS[0].what)).toBe(true)
    expect(isShortSkip('full', SHORT_MODE_SKIPS[0].what)).toBe(false)
    expect(isShortSkip('short', 'some other step')).toBe(false)
  })
})
