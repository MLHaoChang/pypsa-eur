import type { GridReadinessCount } from '../../api/campusElectrical'

/** A `count` as the backend's `readiness_count` builds it, for tests that need the field and not its figures. */
type Over = Partial<Omit<GridReadinessCount, 'text'>> & { text?: Partial<GridReadinessCount['text']> }

export function countFixture(over: Over = {}): GridReadinessCount {
  return {
    before_run: { red_flags: 2, unknown: 2, assumed: 3, pass: 1, pass_after_mitigation: 0, total: 5 },
    after_run: { state: 'not_run', pass: null, judged: null, without_limit: null, not_checked: null },
    ...over,
    text: {
      guided: '2 things to look at · 2 not yet known · grid checks fill in after the run',
      expert: '2 red flags · 2 unknown · 3 assumed · grid checks fill in after the run',
      headline: '1 of 5 grid-readiness checks pass · 2 red flags · grid checks fill in after the run',
      ...over.text,
    },
  }
}
