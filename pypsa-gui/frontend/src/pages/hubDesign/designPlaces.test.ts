// Each place that a sentence of the integrated design names opens its section, in Guided and in Expert.
import { beforeEach, describe, expect, it } from 'vitest'
import type { PlaceId } from '../../api/integratedDesign'
import { useUIStore } from '../../store/uiStore'
import { openPlace } from './designPlaces'

const SECTIONS: [PlaceId, string][] = [
  ['assets', 'assets'], ['goal', 'scenarios'], ['solver', 'scenarios'], ['connection', 'connection'], ['loads', 'loads'],
  ['profiles', 'profiles'], ['finance', 'commercial'],
]

describe('openPlace', () => {
  beforeEach(() => useUIStore.setState({ activeSection: 'readiness', activeSlidePanel: 'hubDesign', flowReturn: null }))
  it.each(SECTIONS)('%s opens section %s', (id, section) => {
    for (const uiMode of ['guided', 'expert'] as const) {
      useUIStore.setState({ uiMode, activeSection: 'readiness' })
      openPlace(id)
      expect(useUIStore.getState().activeSection).toBe(section)
      expect(useUIStore.getState().flowReturn?.section).toBe('readiness')
    }
  })
})
