import { describe, expect, it } from 'vitest'
import { notDecidedNote, studyTimeNote } from './realStarts'

describe('the time a study with real starts takes', () => {
  it('is said with the number of plans, and only where a plan needs real starts', () => {
    expect(studyTimeNote({ real_starts: true, estimated_solves: 9 })).toMatch(/this study makes about 9 plans: it can take several hours/)
    expect(studyTimeNote({ real_starts: true, estimated_solves: 1 })).toMatch(/about 1 plan:/)
    expect(studyTimeNote({ estimated_solves: 9 })).toBeNull()
    expect(studyTimeNote(null)).toBeNull()
  })

  it('names the many simulated years of the reliability check, alone or after the plans', () => {
    expect(studyTimeNote({ many_years: true, estimated_solves: 1 })).toMatch(/^The reliability check .*up to 256,000 years.*about an hour for a plan in stages\.$/)
    expect(studyTimeNote({ many_years: true, real_starts: true, estimated_solves: 9 })).toMatch(/^This site has process units.*The reliability check/)
  })
})

describe('options that are not decided', () => {
  it('are quoted, at most five', () => {
    expect(notDecidedNote('The chosen option', ['n1']))
      .toBe('The chosen option is not decided against “n1”: the costs differ by less than the precision of the plans.')
    expect(notDecidedNote('X', ['a', 'b'])).toContain('against “a” and “b”:')
    expect(notDecidedNote('X', ['a', 'b', 'c', 'd', 'e', 'f', 'g'])).toContain('“d”, “e” and 2 more:')
  })
})
