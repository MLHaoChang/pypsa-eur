import { describe, expect, it } from 'vitest'
import { mismatchAllows, mismatchSentence } from './projectMismatch'

const mismatch = { tab: 'Example North & West', backend: 'Example South' }
const ownProject = '/projects/Example%20North%20%26%20West'
const otherProject = '/projects/Example%20South'

describe('project mismatch gate', () => {
  it('names the projects in their respective roles and says changes are paused', () => {
    expect(mismatchSentence(mismatch)).toBe(
      'This tab shows Example North & West, but the app is now on Example South. Changes from this tab are paused.',
    )
  })

  it.each<[string | undefined, string | undefined]>([
    ['GET', '/network/loads?brief=1'], ['get', ownProject], ['HEAD', otherProject], ['OPTIONS', '/network/loads'],
    [undefined, undefined],
  ])('permits %s %s without writing to the network', (method, url) => {
    expect(mismatchAllows(method, url, mismatch)).toBe(true)
  })

  it.each([
    ['POST', '/network/loads'],
    ['PUT', '/network/loads/example?from=table'],
    ['PaTcH', '/api/network/loads/example'],
    ['DELETE', '/network/loads/example'],
    ['POST', ownProject],
    ['POST', '/network/projects/x/activate'],
    ['POST', '/authority'],
    ['POST', '/memoryless'],
    ['POST', '/chatter'],
    ['PUT', '/local-settings-backup'],
    ['PUT', `${otherProject}/layout`],
    ['POST', `${ownProject}/layout`],
    ['DELETE', `${ownProject}/activate`],
    ['PUT', `${otherProject}/lock`],
    ['DELETE', `${otherProject}/lock/heartbeat`],
    ['PATCH', `${otherProject}/lock`],
    ['POST', `${ownProject}/activate/settings`],
  ])('refuses %s %s', (method, url) => {
    expect(mismatchAllows(method, url, mismatch)).toBe(false)
  })

  it.each([
    ['POST', `${otherProject}/activate`],
    ['post', `${ownProject}/activate/?from=tab`],
    ['Post', 'projects/Example%20South/activate'],
    ['POST', 'https://example.invalid/api/projects/Example%20South/activate?from=tab'],
    ['PUT', `/api${ownProject}/layout?device=example`],
    ['POST', `${otherProject}/lock/`],
    ['DELETE', `${ownProject}/lock`],
    ['POST', `${ownProject}/lock/heartbeat/`],
    ['POST', '/chat'],
    ['POST', '/chat/example/confirm'],
    ['PUT', '/local-settings/interface'],
    ['POST', '/auth/logout'],
    ['PATCH', '/memory/items/example'],
  ])('permits %s %s through its documented exception', (method, url) => {
    expect(mismatchAllows(method, url, mismatch)).toBe(true)
  })

  it.fails('treats a trailing slash on the same named layout as on other project-side routes', () => {
    // The layout exception requires the exact path even when the request names the same sidecar.
    expect(mismatchAllows('PUT', `${ownProject}/layout/`, mismatch)).toBe(true)
  })
})
