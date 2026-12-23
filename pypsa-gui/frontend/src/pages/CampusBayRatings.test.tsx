// The rated current and the price of a switchgear bay as input fields (owner decision BAY-RATING-1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { BayLevel, BayPrice } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import CampusBayRatings from './CampusBayRatings'

const api = vi.hoisted(() => ({ switchgearBays: vi.fn(), saveSwitchgearBays: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: { ...real.campusApi, ...api } }
})

const price = (ik_rated_ka: number, price_eur: number, o: Partial<BayPrice> = {}): BayPrice => ({
  id: `SG_${ik_rated_ka}_${price_eur}`, ik_rated_ka, price_eur, source: 'literature', still_library: null, ...o,
})
const level = (o: Partial<BayLevel> = {}): BayLevel => ({
  vn_kv: 11, i_rated_a: 1250, source: 'assumed', differs: false, prices: [price(25, 40300), price(40, 52400)], ...o,
})
const HV = level({ vn_kv: 132, i_rated_a: 3150, source: 'datasheet', prices: [price(31.5, 343600)] })
const state = (...levels: BayLevel[]) => ({ levels, not_priced_kv: [], price_year: 2025, currency: 'EUR' })
const onChanged = vi.fn()
const mount = (blocked?: string) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <CampusBayRatings name="Hub" onChanged={onChanged} blocked={blocked} />
  </QueryClientProvider>)
const FIELD = 'Rated current per switchgear bay (A), 11 kV'
const PRICE = 'Price per bay for 25 kA (EUR), 11 kV'
const button = () => screen.getByRole('button', { name: 'Save switchgear bays' }) as HTMLButtonElement
const type = async (text: string, field = FIELD) => {
  const input = await screen.findByLabelText(field)
  await userEvent.clear(input)
  if (text) await userEvent.type(input, text)
}

beforeEach(() => { api.switchgearBays.mockResolvedValue(state(HV, level())) })
afterEach(() => { cleanup(); vi.clearAllMocks(); useUIStore.setState({ readOnly: false, readOnlyReason: undefined }) })

describe('CampusBayRatings', () => {
  it('shows each voltage with its value, source and price', async () => {
    mount()
    expect((await screen.findByLabelText(FIELD) as HTMLInputElement).value).toBe('1250')
    const text = screen.getByTestId('switchgear-bays').textContent!
    expect(text).toContain('Assumed')
    expect(text).toContain('Datasheet')
    expect((screen.getByLabelText(PRICE) as HTMLInputElement).value).toBe('40300')
    expect((screen.getByLabelText('Price per bay for 40 kA (EUR), 11 kV') as HTMLInputElement).value).toBe('52400')
    expect((screen.getByLabelText('Price per bay for 31.5 kA (EUR), 132 kV') as HTMLInputElement).value).toBe('343600')
    expect(text).toContain('Published source')
    expect(text).toContain('Prices are in EUR of 2025.')
    expect(text).not.toContain('still the library')
    expect(text).toContain('Rated currents marked Assumed: the price list behind the prices gives none.')
    expect(button().disabled).toBe(true)
  })

  it('saves only what changed, then says that the price is still the library one', async () => {
    const saved = level({ i_rated_a: 2500, source: 'declared',
      prices: [price(25, 40300, { still_library: 'higher' }), price(40, 52400, { still_library: 'higher' })] })
    api.saveSwitchgearBays.mockResolvedValue(state(HV, saved))
    mount()
    await type('2500')
    await userEvent.click(button())
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', { levels: [{ vn_kv: 11, i_rated_a: 2500 }], prices: [] })
    const text = screen.getByTestId('switchgear-bays').textContent!
    expect(text).toContain('Your value')
    expect(text).toContain("At 11 kV you changed the rated current, but the price per bay for 25 kA and 40 kA is still the library's. "
      + 'A bay with a higher rated current usually costs more, so the investment can be too low. Type your own price')
    expect(text).not.toContain('marked Assumed')
    expect(button().disabled).toBe(true)
  })

  it('names no risk of a too low investment when the rated current was lowered', async () => {
    api.switchgearBays.mockResolvedValue(state(level({ i_rated_a: 630, prices: [price(25, 40300, { still_library: 'lower' })] })))
    mount()
    expect((await screen.findByTestId('switchgear-bays')).textContent)
      .toContain("but the price per bay for 25 kA is still the library's. Type your own price")
  })

  it('takes the library price as the user\'s own in one click, which ends the warning', async () => {
    const kept = (source: string, still: 'higher' | null) => level({ i_rated_a: 2500, source: 'declared',
      prices: [price(25, 40300, { source, still_library: still }), price(40, 52400, { source: 'declared' })] })
    api.switchgearBays.mockResolvedValue(state(kept('literature', 'higher')))
    api.saveSwitchgearBays.mockResolvedValue(state(kept('declared', null)))
    mount()
    const keep = await screen.findByRole('button', { name: "keep the library's price at 11 kV as yours" }) as HTMLButtonElement
    await type('2000')
    expect(keep.disabled).toBe(true) // the typed value would be lost
    expect(screen.getByTestId('switchgear-bays').textContent).toContain('as yours. Save your changes first.')
    await type('2500')
    expect(screen.getByTestId('switchgear-bays').textContent).not.toContain('Save your changes first.')
    await userEvent.click(keep)
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', { levels: [], prices: [{ id: 'SG_25_40300', price_eur: 40300 }] })
    expect(screen.getByTestId('switchgear-bays').textContent).not.toContain('still the library')
  })

  it.each([['', null], ['abc', null], ['0', 0], ['-5', -5]])('sends %j to be refused, and shows why', async (text, sent) => {
    api.saveSwitchgearBays.mockRejectedValue({ response: { status: 422, data: { detail: 'must be between 100 and 10000 A' } } })
    mount()
    await type(text)
    await userEvent.click(button())
    expect((await screen.findByRole('alert')).textContent).toBe('must be between 100 and 10000 A')
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', { levels: [{ vn_kv: 11, i_rated_a: sent }], prices: [] })
    expect((screen.getByLabelText(FIELD) as HTMLInputElement).value).toBe(text)
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('saves a price for one short-circuit rating, and together with the rated current', async () => {
    const saved = level({ i_rated_a: 2500, source: 'declared',
      prices: [price(25, 60000, { source: 'declared' }), price(40, 52400, { still_library: 'higher' })] })
    api.saveSwitchgearBays.mockResolvedValue(state(HV, saved))
    mount()
    await type('60000', PRICE)
    expect(button().disabled).toBe(false)
    await type('2500')
    await userEvent.click(button())
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub',
      { levels: [{ vn_kv: 11, i_rated_a: 2500 }], prices: [{ id: 'SG_25_40300', price_eur: 60000 }] })
    expect(screen.getByTestId('switchgear-bays').textContent)
      .toContain("but the price per bay for 40 kA is still the library's.")
  })

  it.each([['', null], ['abc', null], ['0', 0], ['-5', -5]])('sends the price %j to be refused, and marks its field only', async (text, sent) => {
    api.saveSwitchgearBays.mockRejectedValue({ response: { status: 422, data: { detail: 'must be between 1,000 and 10,000,000 EUR' } } })
    mount()
    await type(text, PRICE)
    await userEvent.click(button())
    expect((await screen.findByRole('alert')).textContent).toBe('must be between 1,000 and 10,000,000 EUR')
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', { levels: [], prices: [{ id: 'SG_25_40300', price_eur: sent }] })
    expect(screen.getByLabelText(PRICE).getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByLabelText(FIELD).getAttribute('aria-invalid')).toBe('false')
  })

  it.each([['60,000', 60000], ['1,234,567.5', 1234567.5], ['60,00', null], ['6,0000', null], ['60,', null], [',600', null]])(
    'reads a price typed as %j', async (text, sent) => {
      api.saveSwitchgearBays.mockResolvedValue(state(HV, level()))
      mount()
      await type(text, PRICE)
      await userEvent.click(button())
      expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', { levels: [], prices: [{ id: 'SG_25_40300', price_eur: sent }] })
    })

  it('names the currency of the library', async () => {
    api.switchgearBays.mockResolvedValue({ ...state(level()), currency: 'USD' })
    mount()
    expect(await screen.findByLabelText('Price per bay for 25 kA (USD), 11 kV')).toBeTruthy()
    const text = screen.getByTestId('switchgear-bays').textContent!
    expect(text).toContain('Prices are in USD of 2025.')
    expect(text).not.toContain('EUR')
  })

  it('names what is not checked and what has no price', async () => {
    api.switchgearBays.mockResolvedValue({
      levels: [level({ i_rated_a: null, source: null }), level({ vn_kv: 33, i_rated_a: null, source: null, differs: true })],
      not_priced_kv: [220], price_year: 2025, currency: 'EUR',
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
    done(state(HV, level({ i_rated_a: 2500, source: 'declared' })))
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
    expect(screen.getByLabelText('Rated current per switchgear bay (A), 132 kV').getAttribute('aria-invalid')).toBe('false')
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
