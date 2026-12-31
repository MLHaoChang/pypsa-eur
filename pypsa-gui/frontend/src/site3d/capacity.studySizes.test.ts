import { expect, it } from 'vitest'
import { capOf, withStudySizes } from './capacity'

it('puts the size a Guided study chose on the project\'s own component, and leaves the others alone', () => {
  const rows = [{ name: 'bess_new', p_nom: 0 }, { name: 'pv', p_nom: 0.1 }]
  const [bess, pv] = withStudySizes(rows, { bess_new: 7.52 }, 'p_nom')
  expect(capOf(bess, 'p_nom')).toBe(7.52)
  expect(pv).toBe(rows[1])
  expect(withStudySizes(rows, undefined, 'p_nom')).toBe(rows)
})
