import { describe, expect, it } from 'vitest'
import { anchorSummary, outcomeNote } from './SiteAnchorField'

const done = { anchor: 'saved', buses: 'none', ambient: 'none' }
const texts = (example: Parameters<typeof outcomeNote>[0] extends infer O ? O extends { example?: infer X } ? X : never : never) =>
  outcomeNote({ ...done, example }).map(l => l.text)

describe('SITE-EXAMPLE-1 wording', () => {
  it('never calls an example location confirmed', () => {
    const anchor = { lat: 50.0935, lng: 8.585, source: 'example' as const, confirmed: true }
    expect(anchorSummary({ version: 1, revision: 1, anchor })).toBe('50.0935, 8.585 · example')
  })

  it('says what moved with the location and what stayed', () => {
    expect(texts({ state: 'done', moved: ['a', 'b', 'c'], stayed: ['it_bus'], site: 'moved', site_name: 'Site 1' })).toEqual([
      'Coordinates saved.',
      '3 buses and the site “Site 1” moved with it.',
      'Undo puts back the buses (and a data centre’s outdoor temperature), not the location or the site.',
      '“it_bus” stays where you placed it: move it on the Satellite map.',
    ])
    expect(texts({ state: 'done', moved: [], stayed: ['1', '2', '3', '4', '5', '6', '7'], site: 'stays', site_name: 'Yard' })).toEqual([
      'Coordinates saved.',
      '“1”, “2”, “3”, “4”, “5” and 2 more stay where you placed them: move them on the Satellite map.',
      'The site “Yard” stays: its boundary or buildings belong to the old place. Create a new 3D site for the new location.',
    ])
  })

  it('says when the layout did not move', () => {
    expect(texts({ state: 'failed' })[1]).toMatch(/failed\. Confirm coordinates again/)
    expect(texts({ state: 'not_loaded' })[1]).toMatch(/has not moved\. Open this project/)
  })
})
