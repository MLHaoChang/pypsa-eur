// The steps the short (PR-CI) journey leaves to the scheduled full run. The journey gates each of them through
// isShortSkip and records the skip at the gate (L.skip), so the short report names them the way the full report
// names its own, and the list and the gates cannot drift apart (src/pages/hubDesign/journeySkips.test.ts).
// Kept free of Playwright so a unit test can load it.
export const STEP_DECIDE = 'decide: saved goal, second run and Expert-edit parity'
export const STEP_EXTRA_JOURNEYS = 'extra journeys (campus grid, business case)'

export const SHORT_MODE_SKIPS = [
  { what: STEP_DECIDE, why: 'short mode: only eh_datacenter saves the goal; the second run and Expert-edit parity are full only' },
  { what: STEP_EXTRA_JOURNEYS, why: 'short mode: the scheduled full run covers it, on eh_datacenter only' },
]

/** True only for a step named in SHORT_MODE_SKIPS, in short mode: an unknown name is never skipped. */
export function isShortSkip(mode, what) {
  return mode === 'short' && SHORT_MODE_SKIPS.some(k => k.what === what)
}

/** The reason a short run gives for skipping `what`. */
export function shortSkipReason(what) {
  return SHORT_MODE_SKIPS.find(k => k.what === what)?.why
}
