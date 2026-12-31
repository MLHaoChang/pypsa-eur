import type { GridReadinessCount } from '../../api/campusElectrical'

/** A `count` as the backend's `readiness_count` builds it, for tests that need the field and not its figures. */
type Over = Partial<Omit<GridReadinessCount, 'text'>> & { text?: Partial<GridReadinessCount['text']> }

export function countFixture(over: Over = {}): GridReadinessCount {
  return {
    before_run: { red_flags: 2, unknown: 2, assumed: 3, pass: 1, pass_after_mitigation: 0, total: 5 },
    after_run: { state: 'not_run', pass: null, judged: null, without_limit: null, not_decided: null, not_checked: null },
    ...over,
    text: {
      guided: '2 things to look at · 2 not yet known · grid study not run yet',
      expert: '2 red flags · 2 unknown · 3 assumed · grid study not run yet',
      headline: '1 of 5 grid-readiness checks pass · 2 red flags · grid study not run yet',
      ...over.text,
    },
  }
}
