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
  vn_kv: 11, i_rated_a: 1250, source: 'assumed', differs: false, price_eur_per_bay: [40300, 52400], price_unchanged: false, ...o,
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
    expect(text).toContain('assumed')
    expect(text).toContain('datasheet')
    expect(text).toContain('40,300 to 52,400 EUR per bay')
    expect(text).toContain('343,600 EUR per bay')
    expect(text).not.toContain('still the library')
    expect(button().disabled).toBe(true)
  })

  it('saves only what changed, then says that the price is still the library one', async () => {
    const saved = level({ i_rated_a: 2500, source: 'declared', price_unchanged: true })
    api.saveSwitchgearBays.mockResolvedValue({ levels: [HV, saved], not_priced_kv: [] })
    mount()
    await type('2500')
    await userEvent.click(button())
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(api.saveSwitchgearBays).toHaveBeenCalledWith('Hub', [{ vn_kv: 11, i_rated_a: 2500 }])
    const text = screen.getByTestId('switchgear-bays').textContent!
    expect(text).toContain('your value')
    expect(text).toContain("At 11 kV the price per bay is still the library's.")
    expect(button().disabled).toBe(true)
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
  })
})
