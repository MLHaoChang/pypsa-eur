import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import FrequencyCutsNote, { CUTS_MEANING } from './FrequencyCutsNote'

const held = vi.hoisted(() => ({ flow: undefined as unknown }))
vi.mock('../hooks/useProjectFlow', () => ({ useProjectFlow: () => held }))
const open = vi.hoisted(() => vi.fn())
vi.mock('../layout/flowNavigation', () => ({ openIslandInExpertFrom: open }))
afterEach(cleanup)

it('shows every sentence the server sends, what a cut is, and the way there', () => {
  held.flow = { sections: [{ section: 'results', frequency_cuts_notes: ['Solved with 3 frequency cuts.', 'Studies use them too.'] }] }
  render(<FrequencyCutsNote />)
  const note = screen.getByTestId('frequency-cuts-note')
  expect([...note.querySelectorAll('p')].map(p => p.textContent)).toEqual(['Solved with 3 frequency cuts.', 'Studies use them too.', CUTS_MEANING])
  screen.getByRole('button', { name: /Open Frequency cuts/ }).click()
  expect(open).toHaveBeenCalledWith('Results')
})

it.each([undefined, { sections: [{ section: 'results' }] }])('takes no space without one', flow => {
  held.flow = flow
  expect(render(<FrequencyCutsNote />).container.innerHTML).toBe('')
})
