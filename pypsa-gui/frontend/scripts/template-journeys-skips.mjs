// The steps the short (PR-CI) journey leaves to the scheduled full run: written to the report as skips, so the
// short report names them the way the full report names its own (never a silent pass). Kept free of Playwright
// so a unit test can load it (src/pages/hubDesign/journeySkips.test.ts).
export const SHORT_MODE_SKIPS = [
  { what: 'decide: saved goal, second run and Expert-edit parity', why: 'short mode: the scheduled full run covers them' },
  { what: 'extra journeys (campus grid, business case)', why: 'short mode: the scheduled full run covers them on eh_datacenter' },
]

/** Add the short-mode skips to a journey context; a full run adds none. */
export function recordModeSkips(ctx) {
  if (ctx.mode === 'short') ctx.skips.push(...SHORT_MODE_SKIPS)
}

/** True only for a step named in SHORT_MODE_SKIPS, in short mode: an unknown name is never skipped. */
export function isShortSkip(mode, what) {
  return mode === 'short' && SHORT_MODE_SKIPS.some(k => k.what === what)
}
