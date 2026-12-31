// The rated current of a switchgear bay as an input field (owner decision BAY-RATING-1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { BayLevel } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import CampusBayRatings from './CampusBayRatings'

const api = vi.hoisted(() => ({ switchgearBays: vi.fn(), saveSwitchgearBays: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: { ...real.campusApi, ...api } }
})

const level = (o: Partial<BayLevel> = {}): BayLevel => ({
  vn_kv: 11, i_rated_a: 1250, source: 'assumed', differs: false, price_eur_per_bay: [40300, 52400], price_unchanged: null, ...o,
})
const HV = level({ vn_kv: 132, i_rated_a: 3150, source: 'datasheet', price_eur_per_bay: [343600, 343600] })
const onChanged = vi.fn()
const mount = (blocked?: string) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <CampusBayRatings name="Hub" onChanged={onChanged} blocked={blocked} />
  </QueryClientProvider>)
const FIELD = 'Rated current per switchgear bay at 11 kV (A)'
const button = () => screen.getByRole('button', { name: 'Save rated currents' }) as HTMLButtonElement
const type = async (text: string) => {
  const input = await screen.findByLabelText(FIELD)
  await userEvent.clear(input)
  if (text) await userEvent.type(input, text)
}

beforeEach(() => { api.switchgearBays.mockResolvedValue({ levels: [HV, level()], not_priced_kv: [] }) })
afterEach(() => { cleanup(); vi.clearAllMocks(); useUIStore.setState({ readOnly: false, readOnlyReason: undefined }) })

describe('CampusBayRatings', () => {
  it('shows each voltage with its value, source and price', async () => {
    mount()
    expect((await screen.findByLabelText(FIELD) as HTMLInputElement).value).toBe('1250')
    const text = screen.getByTestId('switchgear-bays').textContent!
    expect(text).toContain('Assumed')
    expect(text).toContain('Datasheet')
    expect(text).toContain('40,300 to 52,400 EUR per bay')
    expect(text).toContain('343,600 EUR per bay')
    expect(text).not.toContain('still the library')
    expect(text).toContain('Assumed: the price list behind the prices gives no rated current.')
    expect(button().disabled).toBe(true)
  })

  it('saves only what changed, then says that the price is still the library one', async () => {
    const saved = level({ i_rated_a: 2500, source: 'declared', price_unchanged: 'higher' })
    api.saveSwitchgearBays.mockResolvedValue({ levels: [HV, saved], not_priced_kv: [] })
    mount()
    await type('2500')
    await userEvent.click(button())
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', [{ vn_kv: 11, i_rated_a: 2500 }])
    const text = screen.getByTestId('switchgear-bays').textContent!
    expect(text).toContain('Your value')
    expect(text).toContain("At 11 kV you changed the rated current, but the price per bay is still the library's. A bay with "
      + 'a higher rated current usually costs more, so the investment can be too low. Check the price in the equipment library (Expert).')
    expect(text).not.toContain('Assumed:')
    expect(button().disabled).toBe(true)
  })

  it('names no risk of a too low investment when the rated current was lowered', async () => {
    api.switchgearBays.mockResolvedValue({ levels: [level({ i_rated_a: 630, price_unchanged: 'lower' })], not_priced_kv: [] })
    mount()
    expect((await screen.findByTestId('switchgear-bays')).textContent).toContain("but the price per bay is still the library's. "
      + 'Check the price in the equipment library (Expert).')
  })

  it.each([['', null], ['abc', null], ['0', 0], ['-5', -5]])('sends %j to be refused, and shows why', async (text, sent) => {
    api.saveSwitchgearBays.mockRejectedValue({ response: { status: 422, data: { detail: 'must be between 100 and 10000 A' } } })
    mount()
    await type(text)
    await userEvent.click(button())
    expect((await screen.findByRole('alert')).textContent).toBe('must be between 100 and 10000 A')
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', [{ vn_kv: 11, i_rated_a: sent }])
    expect((screen.getByLabelText(FIELD) as HTMLInputElement).value).toBe(text)
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('names what is not checked and what has no price', async () => {
    api.switchgearBays.mockResolvedValue({
      levels: [level({ i_rated_a: null, source: null }), level({ vn_kv: 33, i_rated_a: null, source: null, differs: true })],
      not_priced_kv: [220],
    })
    mount()
    const text = (await screen.findByTestId('switchgear-bays')).textContent!
    expect(text).toContain('At 11 kV no rated current is set, so the bay current is not checked.')
    expect(text).toContain('At 33 kV the library has different rated currents.')
    expect(text).toContain('Bays not priced at 220 kV: the library has no switchgear there.')
  })

  it('does not save over unsaved library text, nor for a viewer', async () => {
    mount('Save the text first.')
    await type('2500')
    expect(button().disabled).toBe(true)
    expect(screen.getByTestId('switchgear-bays').textContent).toContain('Save the text first.')
    cleanup()
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' })
    mount()
    expect((await screen.findByLabelText(FIELD) as HTMLInputElement).disabled).toBe(true)
    expect(screen.getByTestId('switchgear-bays').textContent).toContain('You can view this project but not change it.')
  })

  it('takes no typing while it saves, so none is lost', async () => {
    let done: (d: unknown) => void = () => {}
    api.saveSwitchgearBays.mockReturnValue(new Promise(r => { done = r }))
    mount()
    await type('2500')
    await userEvent.click(button())
    const input = screen.getByLabelText(FIELD) as HTMLInputElement
    await waitFor(() => expect(input.disabled).toBe(true))
    done({ levels: [HV, level({ i_rated_a: 2500, source: 'declared' })], not_priced_kv: [] })
    await waitFor(() => expect(input.disabled).toBe(false))
    expect(input.value).toBe('2500')
  })

  it('marks the refused field, not the others', async () => {
    api.saveSwitchgearBays.mockRejectedValue({ response: { status: 422, data: { detail: 'must be between 100 and 10000 A' } } })
    mount()
    await type('0')
    await userEvent.click(button())
    const alert = await screen.findByRole('alert')
    const input = screen.getByLabelText(FIELD)
    expect(input.getAttribute('aria-invalid')).toBe('true')
    expect(input.getAttribute('aria-describedby')!.split(' ')).toContain(alert.id)
    expect(screen.getByLabelText('Rated current per switchgear bay at 132 kV (A)').getAttribute('aria-invalid')).toBe('false')
  })

  it('says why when the stored library cannot be used', async () => {
    const detail = "The project's equipment library cannot be read. Reset it to the default in the equipment library (Expert)."
    api.switchgearBays.mockRejectedValue({ response: { status: 422, data: { detail } } })
    mount()
    expect(await screen.findByText(detail)).toBeTruthy()
    expect(screen.queryByText(/Try again/)).toBeNull()
  })

  it('says in words that the bays could not be read', async () => {
    api.switchgearBays.mockRejectedValue(new Error('Network Error'))
    mount()
    expect(await screen.findByText('The switchgear bays could not be read. Try again in a moment.')).toBeTruthy()
  })
})
