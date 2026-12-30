import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StudyBasisCard, StudyBasisTable } from './StudyBasis'
import { plainSentence, pocText, problemText, SOURCE_WORDS, sourceText, valueText } from './studyBasisWords'
import * as nav from '../../layout/flowNavigation'
import { studyBasisApi, type StudyBasis, type StudyBasisState } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'

vi.mock('../../layout/flowNavigation', () => ({ openStudyBasis: vi.fn(), openReliabilityGoal: vi.fn(), openCo2Limit: vi.fn(), openCfeTarget: vi.fn(), openGridCodeFromBasis: vi.fn() }))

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
  it('says each criterion in plain words: no symbols, units in words', () => {
    const c = BASIS.criteria
    expect(plainSentence('availability', c.availability)).toBe('Allowed shortfall: at most 3 hours a year (LOLE)')
    expect(plainSentence('poc_ramp', c.poc_ramp)).toBe('Ramp at the connection: at most 4 MW per minute')
    expect(plainSentence('pst', c.pst)).toBe('Flicker (Pst): at most 0.8')
    expect(plainSentence('frequency_band', c.frequency_band)).toBe('Frequency: between 49 and 51 Hz')
    expect(plainSentence('voltage_band', c.voltage_band)).toBe('Voltage: between 0.9 and 1.1 per unit')
    expect(plainSentence('co2', c.co2)).toBe('CO₂ limit: reported, no target')
    expect(plainSentence('cfe', c.cfe)).toBe('Carbon-free energy target: at least 90 %')
    expect(plainSentence('cost_basis', c.cost_basis)).toBe('Prices in 2025 money (€)')
    expect(plainSentence('cost_basis', { ...c.cost_basis, value: null })).toBe('Prices: money year not set')
  })
  it('shows a value with its unit in words, a band as a range and none as a dash', () => {
    expect(valueText(BASIS.criteria.voltage_band)).toBe('0.9 to 1.1 per unit')
    expect(valueText(BASIS.criteria.availability)).toBe('3 hours a year')
    expect(valueText(BASIS.criteria.co2)).toBe('—')
    expect(valueText(BASIS.criteria.cost_basis)).toBe('2025 money (€)')
    expect(valueText({ ...BASIS.criteria.thd, value: 0.1 + 0.2 })).toBe('0.3 %')
  })
  it('names a criterion by its label in a problem, with one lead', () => {
    expect(problemText('the stored study basis is invalid: criterion thd has no unit'))
      .toBe('The stored study basis is invalid: Voltage THD at the point of connection has no unit.')
    expect(problemText('the project has no template marker, so the default study basis cannot be built'))
      .toBe('The study basis cannot be read: the project has no template marker, so the default study basis cannot be built.')
  })
  it('a note names a site type in words and starts with a capital', () => {
    expect(sourceText({ ...BASIS.criteria.availability, note: "assumed: the weak_flexible pack's own LOLE target" }))
      .toBe("Assumed: the weak or limited pack's own LOLE target")
  })
  it('names the point of connection by display name', () => {
    expect(pocText(BASIS.boundary)).toBe('Grid import at bus Grid')
    expect(pocText({ ...BASIS.boundary, poc: { bus: 'grid', link: null } })).toBe('Grid')
    expect(pocText({ ...BASIS.boundary, poc: null })).toBeNull()
  })
})

describe('Guided card and Expert table read the same basis', () => {
  it('one read serves both; Guided leaves out the goals the card edits above', async () => {
    const spy = mount({ basis: BASIS, default: true, problem: null })
    await screen.findByTestId('study-basis-card-poc_ramp')
    expect(spy).toHaveBeenCalledTimes(1)
    for (const id of Object.keys(BASIS.criteria)) expect(screen.getByTestId(`study-basis-row-${id}`)).toBeTruthy()
    for (const id of ['availability', 'co2', 'cfe']) expect(screen.queryByTestId(`study-basis-card-${id}`)).toBeNull()
    for (const id of ['poc_ramp', 'thd', 'pst', 'unbalance', 'frequency_band', 'voltage_band', 'cost_basis']) {
      expect(screen.getByTestId(`study-basis-card-${id}`)).toBeTruthy()
    }
    expect(screen.getByTestId('study-basis-card-goals').textContent).toBe('Plus the goals above')
  })
  it('marks a user choice Assumed in both, a cited value never; Expert names the source', async () => {
    mount({ basis: BASIS, default: true, problem: null })
    await screen.findByTestId('study-basis-card-thd')
    expect(screen.getByTestId('study-basis-card-thd-assumed').textContent).toBe('Assumed')
    expect(screen.getByTestId('study-basis-row-thd-assumed').textContent).toBe('Assumed')
    expect(screen.queryByTestId('study-basis-card-frequency_band-assumed')).toBeNull()
    expect(screen.getByTestId('study-basis-row-thd').textContent).toContain('Template default')
    // A cited template default with no grid code set: the template's, cited, never Assumed (UX 44).
    expect(screen.getByTestId('study-basis-row-frequency_band').textContent).toContain('Template default')
    expect(screen.queryByTestId('study-basis-row-frequency_band-assumed')).toBeNull()
    expect(screen.getByTestId('study-basis-row-frequency_band-note').textContent).toBe('EU RfG and DCC, Continental Europe')
    expect(screen.getByTestId('study-basis-row-cost_basis').textContent).toContain('Set in finance settings')
    expect(screen.getByTestId('study-basis-row-availability').textContent).toContain('3 hours a year')
    expect(screen.getByTestId('study-basis-row-availability').textContent).toContain('Allowed shortfall')
    expect(screen.getByTestId('study-basis-row-availability').textContent).not.toContain('LOLE')
    expect(screen.getByTestId('study-basis-origin').textContent).toBe('(template default)')
  })
  it('a goal row names Goal as its source and opens its own value', async () => {
    mount({ basis: BASIS, default: true, problem: null })
    fireEvent.click(await screen.findByTestId('study-basis-row-co2-goal'))
    expect(nav.openCo2Limit).toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('study-basis-row-cfe-goal'))
    expect(nav.openCfeTarget).toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('study-basis-row-availability-goal'))
    expect(nav.openReliabilityGoal).toHaveBeenCalled()
  })
  it('a stored basis reads Set by you on each overridden row only, with no Assumed chip there', async () => {
    mount({ basis: BASIS, default: false, problem: null, overridden: ['thd'] })
    await screen.findByTestId('study-basis-row-thd')
    expect(screen.getByTestId('study-basis-row-thd').textContent).toContain('Set by you')
    expect(screen.queryByTestId('study-basis-row-thd-assumed')).toBeNull()
    expect(screen.getByTestId('study-basis-row-poc_ramp').textContent).toContain('Template default')
    expect(screen.getByTestId('study-basis-row-poc_ramp-assumed')).toBeTruthy()
    expect(screen.getByTestId('study-basis-origin').textContent).toBe('(stored for this project)')
  })
  it('a ramp saved in Connection reads Set by you with the note Connection gave it (DC 40c, UX 3)', async () => {
    const poc_ramp = { value: 7.5, unit: 'MW/min', pass_rule: '<=' as const, source: 'user_choice' as const,
      note: 'set in Connection limits; no note given' }
    mount({ basis: { ...BASIS, criteria: { ...BASIS.criteria, poc_ramp } }, default: false, problem: null, overridden: ['poc_ramp'] })
    const row = await screen.findByTestId('study-basis-row-poc_ramp')
    expect(row.textContent).toContain(SOURCE_WORDS.user)
    expect(row.textContent).toContain('7.5')
    expect(screen.queryByTestId('study-basis-row-poc_ramp-assumed')).toBeNull()
    expect(screen.getByTestId('study-basis-row-poc_ramp-note').textContent).toBe('Set in Connection limits; no note given')
  })
  it('a criterion the set grid code states reads Grid code and offers no Change (DC-COH-D3)', async () => {
    useUIStore.setState({ readOnly: false } as never)
    const pst = { value: 0.6, unit: 'Pst', pass_rule: '<=' as const, source: 'code' as const, cite: 'SAGC test profile: §4' }
    mount({
      basis: { ...BASIS, criteria: { ...BASIS.criteria, pst } }, default: false, problem: null,
      held_by_grid_code: { pst: 'SAGC test profile', thd: 'SAGC test profile' },
      set_aside: { pst: { ...BASIS.criteria.pst, value: 0.7 } },
      grid_code_notes: { voltage_band: 'not set by the grid code: it states one band per voltage level' },
    } as StudyBasisState)
    await screen.findByTestId('study-basis-row-pst')
    expect(screen.getByTestId('study-basis-row-pst').textContent).toContain('Grid code')
    expect(screen.queryByTestId('study-basis-row-pst-assumed')).toBeNull()
    expect(screen.queryByTestId('study-basis-row-pst-change')).toBeNull()
    expect(screen.getByTestId('study-basis-row-pst-set-aside').textContent).toBe('Your value 0.7 is set aside while the grid code sets this limit.')
    // A limit the code assumes reads Grid code, Assumed.
    expect(screen.getByTestId('study-basis-row-thd').textContent).toContain('Grid code')
    expect(screen.getByTestId('study-basis-row-thd-assumed').textContent).toBe('Assumed')
    expect(screen.queryByTestId('study-basis-row-thd-change')).toBeNull()
    expect(screen.getByTestId('study-basis-row-voltage_band-code-note').textContent).toBe('Not set by the grid code: it states one band per voltage level')
    expect(screen.getByTestId('study-basis-row-voltage_band-change')).toBeTruthy()
    // A row with no Change says where the value is changed, one link per row.
    expect(screen.queryByTestId('study-basis-row-voltage_band-grid-code')).toBeNull()
    fireEvent.click(screen.getByTestId('study-basis-row-pst-grid-code'))
    expect(nav.openGridCodeFromBasis).toHaveBeenCalled()
    expect(screen.getByTestId('study-basis-row-pst-grid-code').textContent).toBe('Change the grid code in Grid connection ›')
  })
  it('shows the boundary in both, by display name', async () => {
    mount({ basis: BASIS, default: false, problem: null })
    expect((await screen.findByTestId('study-basis-card-boundary')).textContent)
      .toBe('Connected to the grid and able to run as an island. Point of connection: Grid import at bus Grid.')
    expect(screen.getByTestId('study-basis-boundary-poc').textContent).toBe('Grid import at bus Grid')
    expect(screen.getByTestId('study-basis-boundary-out').textContent).toBe('the public network beyond the point of connection')
  })
  it('Guided links to the full table in Expert', async () => {
    mount({ basis: BASIS, default: true, problem: null })
    fireEvent.click(await screen.findByTestId('study-basis-card-open'))
    expect(nav.openStudyBasis).toHaveBeenCalledWith('What this study must meet')
  })
  it('an unreadable stored basis shows its problem, never the default', async () => {
    mount({ basis: null, default: false, problem: 'the stored study basis is invalid: criterion thd has no unit' })
    expect((await screen.findByTestId('study-basis-card-problem')).textContent)
      .toBe('The stored study basis is invalid: Voltage THD at the point of connection has no unit.')
    expect(screen.getByTestId('study-basis-table-problem').textContent).toContain('Voltage THD at the point of connection has no unit')
    expect(screen.queryByTestId('study-basis-card-poc_ramp')).toBeNull()
    expect(screen.queryByTestId('study-basis-row-availability')).toBeNull()
    expect(screen.queryByTestId('study-basis-origin')).toBeNull()
    expect(screen.getByTestId('study-basis-card-open')).toBeTruthy()
  })
  it('a failed read offers Try again', async () => {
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
