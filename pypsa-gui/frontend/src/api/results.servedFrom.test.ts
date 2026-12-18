// Template-e2e 58: which solve a results reply came from, read from the X-Results-Source header.
import { describe, expect, it } from 'vitest'
import { AxiosHeaders } from 'axios'
import { servedFrom } from './results'

describe('servedFrom', () => {
  it('reads the header from axios headers and plain objects', () => {
    expect(servedFrom(new AxiosHeaders({ 'X-Results-Source': 'study' }))).toBe('study')
    expect(servedFrom({ 'x-results-source': 'study' })).toBe('study')
  })
  it('anything else is the live solve', () => {
    for (const h of [undefined, {}, new AxiosHeaders(), { 'x-results-source': 'other' }]) expect(servedFrom(h)).toBe('live')
  })
})
