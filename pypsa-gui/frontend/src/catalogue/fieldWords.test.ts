import { describe, expect, it } from 'vitest'
import { fieldWord, isCatalogued, midSentence, withLedgerWords } from './fieldWords'

describe('fieldWord', () => {
  it("reads the catalogue's plain name for the owner", () => {
    expect(fieldWord('p_nom', 'StorageUnit')).toBe('Power')
    expect(fieldWord('p_nom', 'Generator')).toBe('Capacity')
    expect(fieldWord('bus0', 'Transformer')).toBe('High-voltage side')
    expect(fieldWord('timezone', 'site')).toBe('Site time zone')
  })
  it('without an owner, or one that lacks the field, takes the most common plain name', () => {
    expect(fieldWord('p_nom')).toBe('Capacity')
    expect(fieldWord('p_nom', 'Bus')).toBe('Capacity')
    expect(fieldWord('marginal_cost')).toBe('Running cost')
  })
  it('names a flow target that is not a parameter, and nothing else', () => {
    expect(fieldWord('business_case')).toBe('Business case')
    expect(isCatalogued('business_case')).toBe(false)
    expect(fieldWord('no_such_field')).toBeUndefined()
  })
})

describe('withLedgerWords', () => {
  it("adds the ledger's label only where the catalogue holds no entry (a template never renames)", () => {
    const words = withLedgerWords([
      { field: 'eh_sk_mva', label: 'Fault level at the connection point', component: 'Bus' },
      { field: 'connection_ramp', label: 'Connection ramp limit' },
      { label: 'No field' },
    ])
    expect(words('eh_sk_mva', 'Bus')).toBe('Fault level at the connection point')
    expect(words('connection_ramp')).toBe('Connection ramp limit')
    expect(words('oscillation')).toBeUndefined()
    expect(withLedgerWords(null)('p_nom', 'Generator')).toBe('Capacity')
  })
})

describe('midSentence', () => {
  it('lowers the first letter inside a sentence, but keeps an acronym', () => {
    expect(midSentence('Smallest size')).toBe('smallest size')
    expect(midSentence('DC/AC ratio')).toBe('DC/AC ratio')
    expect(midSentence('LOLE target')).toBe('LOLE target')
  })
})
