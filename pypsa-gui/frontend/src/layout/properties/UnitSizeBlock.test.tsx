// E4-56: the unit size on a generator's or Link's form.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import UnitSizeBlock, { countedAs, sizeProblem } from './UnitSizeBlock'
import type { UnitSizeEntry } from '../../api/unitSize'

const api = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn() }))
vi.mock('../../api/unitSize', () => ({ unitSizeApi: api }))

const entry = (more: Partial<UnitSizeEntry> = {}): UnitSizeEntry => ({
  counted: true, unit_mw: null, capacity_mw: 40, units: 1, source: 'none', assumed: true, elsewhere: [], also: [], problem: null, ...more,
})
const ISLAND = { place: 'the island settings', mw: 10, assumed: true }

function show(data: UnitSizeEntry, component: 'Generator' | 'Link' = 'Generator') {
  api.read.mockResolvedValue(data)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><UnitSizeBlock component={component} name="gas 1" /></QueryClientProvider>)
}

const saveButton = () => screen.getByRole<HTMLButtonElement>('button', { name: /Save size/ })

beforeEach(() => { api.read.mockReset(); api.save.mockReset() })
afterEach(cleanup)

describe('a size two assets share', () => {
  it('says which other one', async () => {
    show(entry({ unit_mw: 10, units: 4, also: ['Link'] }))
    expect((await screen.findByTestId('unit-size-block')).textContent).toContain('The Link of the same name uses this size too.')
  })
})

describe('how the plant counts', () => {
  it.each([
    [entry(), 'No size entered: all 40 MW count as one unit and fail together.'],
    [entry({ units: 4, elsewhere: [ISLAND] }), 'Counts as 4 units of up to 10 MW, from the island settings.'],
    [entry({ unit_mw: 10, units: 4, assumed: false, elsewhere: [ISLAND] }), 'Counts as 4 units.'],
    [entry({ unit_mw: 50, assumed: false }), 'Counts as one unit.'],
    [entry({ units: 0, capacity_mw: 0 }), 'No capacity yet: the units are counted once it has one.'],
  ])('says it in one sentence (%#)', (e, words) => expect(countedAs(e)).toBe(words))

  it.each([['', true], ['10', true], ['0', false], ['-2', false], ['ten', false]])('reads %j', (text, ok) =>
    expect(sizeProblem(text) === null).toBe(ok))
})

describe('the block', () => {
  it('saves a typed size against the one it showed, and shows the new count', async () => {
    api.save.mockResolvedValue(entry({ unit_mw: 10, units: 4, assumed: false }))
    show(entry())
    const input = await screen.findByLabelText('Unit size (MW)')
    expect(saveButton().disabled).toBe(true)
    expect(screen.getByTestId('unit-size-count').textContent).toContain('Assumed')
    await userEvent.type(input, '10')
    await userEvent.click(screen.getByRole('button', { name: /Save size/ }))
    await waitFor(() => expect(screen.getByTestId('unit-size-count').textContent).toContain('Counts as 4 units.'))
    expect(api.save).toHaveBeenCalledWith('Generator', 'gas 1', 10, null)
    expect(screen.getByTestId('unit-size-count').textContent).not.toContain('Assumed')
  })

  it('takes the size out when it is emptied', async () => {
    api.save.mockResolvedValue(entry())
    show(entry({ unit_mw: 10, units: 4, assumed: false }))
    await userEvent.clear(await screen.findByLabelText('Unit size (MW)'))
    await userEvent.click(screen.getByRole('button', { name: /Save size/ }))
    await waitFor(() => expect(api.save).toHaveBeenCalledWith('Generator', 'gas 1', null, 10))
  })

  it('does not save what is no size', async () => {
    show(entry())
    await userEvent.type(await screen.findByLabelText('Unit size (MW)'), '0')
    expect(screen.getByRole('alert').textContent).toContain('Enter a number of MW above 0, or leave it empty.')
    expect(saveButton().disabled).toBe(true)
  })

  it('shows two sizes that differ with what to do, and an assumed one that gives way', async () => {
    const problem = 'The unit size of “gas 1” is 10 MW in the Unit size field and 20 MW in the island settings.'
    const { unmount } = show(entry({ unit_mw: 10, units: null, assumed: null, problem }))
    expect((await screen.findByTestId('unit-size-problem')).textContent).toContain(problem)
    expect(screen.queryByTestId('unit-size-count')).toBeNull()
    unmount()
    show(entry({ unit_mw: 20, units: 2, assumed: false, elsewhere: [ISLAND] }))
    expect(await screen.findByText('Not used: 10 MW, assumed in the island settings.')).toBeTruthy()
  })

  it('stays there when the size cannot be read, with the reason and another try', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    api.read.mockRejectedValueOnce({ response: { status: 422, data: { detail: 'island.json is not valid JSON.' } } })
    render(<QueryClientProvider client={qc}><UnitSizeBlock component="Generator" name="gas 1" /></QueryClientProvider>)
    expect((await screen.findByTestId('unit-size-unread')).textContent).toContain('The unit size could not be read: island.json is not valid JSON.')
    api.read.mockResolvedValue(entry())
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('Unit size (MW)')).toBeTruthy()
  })

  it('keeps what was typed when a save fails for another reason, and tries it again', async () => {
    api.save.mockRejectedValueOnce(new Error('Network Error'))
    show(entry())
    await userEvent.type(await screen.findByLabelText('Unit size (MW)'), '10')
    await userEvent.click(saveButton())
    expect((await screen.findByTestId('unit-size-refusal')).textContent).toContain('Network Error')
    api.save.mockResolvedValue(entry({ unit_mw: 10, units: 4, assumed: false }))
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(screen.getByTestId('unit-size-count').textContent).toContain('Counts as 4 units.'))
    expect(api.save).toHaveBeenLastCalledWith('Generator', 'gas 1', 10, null)
  })

  it('says a refused save and reads the size again', async () => {
    const message = 'The unit size was changed elsewhere. Reload to see it before saving.'
    api.save.mockRejectedValue({ isAxiosError: true, response: { status: 409, data: { detail: { code: 'unit_size_changed', message } } } })
    show(entry())
    await userEvent.type(await screen.findByLabelText('Unit size (MW)'), '10')
    await userEvent.click(screen.getByRole('button', { name: /Save size/ }))
    expect((await screen.findByTestId('unit-size-refusal')).textContent).toContain(message)
    api.read.mockResolvedValue(entry({ unit_mw: 20, units: 2, assumed: false }))
    await userEvent.click(screen.getByRole('button', { name: 'Reload' }))
    await waitFor(() => expect(screen.getByLabelText<HTMLInputElement>('Unit size (MW)').value).toBe('20'))
  })

  it('is not there for an asset the studies draw no outages for', async () => {
    show(entry({ counted: false }))
    await waitFor(() => expect(api.read).toHaveBeenCalled())
    expect(screen.queryByTestId('unit-size-block')).toBeNull()
  })

  it('says for a Link which MW are meant', async () => {
    show(entry(), 'Link')
    expect(await screen.findByText(/In MW of what the Link takes in/)).toBeTruthy()
  })
})
