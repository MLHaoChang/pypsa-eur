import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StudyBasisCard, StudyBasisTable } from './StudyBasis'
import { plainSentence, valueText } from './studyBasisWords'
import { studyBasisApi, type StudyBasis, type StudyBasisState } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'

// The template default's shape (`basis.default_basis` for the data-centre template), generic values.
const BASIS: StudyBasis = {
  schema_version: 1,
  boundary: {
    poc: { bus: 'grid', link: 'grid_import' },
    assets_in: ['every component in the project network'],
    assets_out: ['the public network beyond the point of connection'],
    grid_role: 'both',
  },
  criteria: {
    availability: { value: 3, unit: 'h/yr', pass_rule: '<=', source: 'user_choice', metric: 'LOLE', note: 'assumed: the pack target' },
    poc_ramp: { value: 4, unit: 'MW/min', pass_rule: '<=', source: 'user_choice', note: 'assumed placeholder' },
    thd: { value: 3, unit: '%', pass_rule: '<=', source: 'user_choice', note: 'generic placeholder' },
    pst: { value: 0.8, unit: 'Pst', pass_rule: '<=', source: 'user_choice', note: 'generic placeholder' },
    unbalance: { value: 2, unit: '%', pass_rule: '<=', source: 'user_choice', note: 'generic placeholder' },
    frequency_band: { value: [49, 51], unit: 'Hz', pass_rule: 'within', source: 'code', cite: 'EU RfG and DCC, Continental Europe' },
    voltage_band: { value: [0.9, 1.1], unit: 'pu', pass_rule: 'within', source: 'user_choice', note: 'generic placeholder' },
    co2: { value: null, unit: 't/yr', pass_rule: 'reported', source: 'user_choice', note: 'no CO2 cap set' },
    cfe: { value: 90, unit: '%', pass_rule: '>=', source: 'user_choice', note: 'typed' },
    cost_basis: { value: 2025, unit: 'EUR money year', pass_rule: 'reported', source: 'user_choice', note: 'finance settings' },
  },
}

function mount(state: StudyBasisState | Error | 'pending') {
  useUIStore.setState({ currentProject: 'p' } as never)
  const spy = vi.spyOn(studyBasisApi, 'get')
  if (state === 'pending') spy.mockReturnValue(new Promise(() => {}))
  else if (state instanceof Error) spy.mockRejectedValue(state)
  else spy.mockResolvedValue(state)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><StudyBasisCard /><StudyBasisTable /></QueryClientProvider>)
  return spy
}
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('study basis words', () => {
  it('says each criterion in plain words', () => {
    const c = BASIS.criteria
    expect(plainSentence('availability', c.availability)).toBe('Hours without power: at most 3 h a year (LOLE)')
    expect(plainSentence('pst', c.pst)).toBe('Flicker (Pst): at most 0.8')
    expect(plainSentence('frequency_band', c.frequency_band)).toBe('Frequency kept within 49–51 Hz')
    expect(plainSentence('co2', c.co2)).toBe('CO2: reported, no target')
    expect(plainSentence('cfe', c.cfe)).toBe('Carbon-free energy: at least 90 %')
    expect(plainSentence('cost_basis', c.cost_basis)).toBe('Costs in EUR of 2025')
    expect(plainSentence('cost_basis', { ...c.cost_basis, value: null })).toBe('Costs: money year not set')
  })
  it('shows a value with its unit, a band as a range and none as a dash', () => {
    expect(valueText(BASIS.criteria.voltage_band)).toBe('0.9–1.1 pu')
    expect(valueText(BASIS.criteria.co2)).toBe('—')
    expect(valueText({ ...BASIS.criteria.thd, value: 0.1 + 0.2 })).toBe('0.3 %')
  })
})

describe('Guided card and Expert table read the same basis', () => {
  it('lists every criterion in both, assumed while a user choice, cited when a code', async () => {
    const spy = mount({ basis: BASIS, default: true, problem: null })
    await screen.findByTestId('study-basis-card-availability')
    expect(spy).toHaveBeenCalledTimes(1)
    for (const id of Object.keys(BASIS.criteria)) {
      expect(screen.getByTestId(`study-basis-card-${id}`)).toBeTruthy()
      expect(screen.getByTestId(`study-basis-row-${id}`)).toBeTruthy()
    }
    expect(screen.getByTestId('study-basis-card-thd-assumed')).toBeTruthy()
    expect(screen.queryByTestId('study-basis-card-frequency_band-assumed')).toBeNull()
    expect(screen.queryByTestId('study-basis-row-frequency_band-assumed')).toBeNull()
    expect(screen.getByTestId('study-basis-row-frequency_band').textContent).toContain('EU RfG and DCC')
    expect(screen.getByTestId('study-basis-row-availability').textContent).toContain('3 h/yr')
    expect(screen.getByTestId('study-basis-origin').textContent).toBe('(template default)')
  })
  it('shows the boundary in both', async () => {
    mount({ basis: BASIS, default: false, problem: null })
    expect((await screen.findByTestId('study-basis-card-boundary')).textContent)
      .toBe('Connected to the grid and able to run as an island, connected at grid_import at bus grid')
    expect(screen.getByTestId('study-basis-boundary-poc').textContent).toBe('grid_import at bus grid')
    expect(screen.getByTestId('study-basis-boundary-out').textContent).toBe('the public network beyond the point of connection')
    expect(screen.getByTestId('study-basis-origin').textContent).toBe('(stored for this project)')
  })
  it('an unreadable stored basis shows its problem, never the default', async () => {
    mount({ basis: null, default: false, problem: 'the stored study basis is invalid: criterion thd has no unit' })
    expect((await screen.findByTestId('study-basis-card-problem')).textContent).toContain('criterion thd has no unit')
    expect(screen.getByTestId('study-basis-table-problem').textContent).toContain('criterion thd has no unit')
    expect(screen.queryByTestId('study-basis-card-availability')).toBeNull()
    expect(screen.queryByTestId('study-basis-row-availability')).toBeNull()
    expect(screen.queryByTestId('study-basis-origin')).toBeNull()
  })
  it('loading, then a failed read offers Try again', async () => {
    const spy = mount(new Error('x'))
    const again = await screen.findAllByText('Try again')
    expect(screen.getByTestId('study-basis-card-error')).toBeTruthy()
    fireEvent.click(again[0])
    await waitFor(() => expect(spy.mock.calls.length).toBeGreaterThan(1))
  })
  it('shows a loading line while pending', () => {
    mount('pending')
    expect(screen.getByTestId('study-basis-card-loading')).toBeTruthy()
    expect(screen.getByTestId('study-basis-table-loading')).toBeTruthy()
  })
})
