import { describe, expect, it } from 'vitest'
import { fieldWords } from './flowItems'
import { withLedgerWords } from '../catalogue/fieldWords'

const link = { section: 'connection' as const, component: 'Link', entity: 'grid_import' }

describe('fieldWords', () => {
  it('adds the field label when there is one', () => {
    expect(fieldWords({ ...link, field: 'efficiency' })).toBe("Connection & grid › Link “grid_import” › Efficiency")
  })
  it('shows the entity alone for a field with no label', () => {
    expect(fieldWords({ ...link, field: 'connection_ramp' })).toBe("Connection & grid › Link “grid_import”")
    expect(fieldWords(link)).toBe("Connection & grid › Link “grid_import”")
  })
  it("takes the template ledger's label for a field the catalogue does not hold, never over the catalogue's", () => {
    const words = withLedgerWords([
      { label: 'Connection ramp limit', field: 'connection_ramp' },
      { label: 'Import efficiency', field: 'efficiency' },
      { label: 'No field here' },
    ])
    expect(fieldWords({ ...link, field: 'connection_ramp' }, words))
      .toBe("Connection & grid › Link “grid_import” › Connection ramp limit")
    expect(words('efficiency', 'Link')).toBe('Efficiency')
  })
  it('leaves the label out when the message already opens with it', () => {
    const own: Record<string, string> = { connection_ramp: 'Connection ramp limit', target_lole_h: 'Allowed shortfall:' }
    const labels = (f: string) => own[f]
    expect(fieldWords({ ...link, field: 'connection_ramp' }, labels, 'Connection ramp limit: 4 MW/min (assumed)'))
      .toBe("Connection & grid › Link “grid_import”")
    expect(fieldWords({ ...link, field: 'connection_ramp' }, labels, 'connection ramp LIMIT is not set'))
      .toBe("Connection & grid › Link “grid_import”")
    expect(fieldWords({ ...link, field: 'connection_ramp' }, labels, 'Ramp is 4 MW/min'))
      .toBe("Connection & grid › Link “grid_import” › Connection ramp limit")
    // Nothing to add when the label was all there was.
    expect(fieldWords({ section: 'scenarios', component: null, entity: null, field: 'target_lole_h' }, labels,
      'Allowed shortfall: 3 h/yr')).toBeNull()
  })
  it('names a labelled field that has no entity, and nothing otherwise', () => {
    expect(fieldWords({ section: 'scenarios', component: null, entity: null, field: 'target_lole_h' }))
      .toBe('Scenarios & optimisation › Allowed shortfall')
    expect(fieldWords({ section: 'scenarios', component: null, entity: null, field: 'no_label' })).toBeNull()
  })
})
