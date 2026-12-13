import { describe, expect, it } from 'vitest'
import { fieldWord } from '../../catalogue/fieldWords'
import { parameterWord } from './workbookWords'

describe('parameterWord', () => {
  it('shows the catalogue label for an engine key, the same one the rest of the app uses', () => {
    for (const key of ['marginal_cost', 'capital_cost', 'p_nom', 'efficiency']) {
      const label = fieldWord(key)
      expect(label, key).toBeTruthy()
      expect(parameterWord(key)).toBe(label)
      expect(parameterWord(key)).not.toBe(key)
    }
    expect(parameterWord('marginal_cost')).toBe('Running cost')
  })
  it('keeps text that is not an engine key, and a blank as blank', () => {
    expect(parameterWord('Capital cost (€/MW)')).toBe('Capital cost (€/MW)')
    expect(parameterWord(null)).toBe('')
  })
})
