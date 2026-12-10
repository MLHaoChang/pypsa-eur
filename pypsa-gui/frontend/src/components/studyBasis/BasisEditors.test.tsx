import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StudyBasisTable } from './StudyBasis'
import { refusalText } from './BasisEditors'
import { studyBasisApi, type StudyBasis, type StudyBasisState } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'

vi.mock('../../layout/flowNavigation', () => ({ openStudyBasis: vi.fn(), openReliabilityGoal: vi.fn() }))

const BASIS: StudyBasis = {
  schema_version: 1,
  boundary: {
    poc: { bus: 'grid', link: 'grid_import' },
    assets_in: ['every component in the project network'],
    assets_out: ['the public network beyond the point of connection'],
    grid_role: 'both',
  },
  criteria: {
    availability: { value: 3, unit: 'h/yr', pass_rule: '<=', source: 'user_choice', metric: 'LOLE', note: 'assumed' },
    thd: { value: 3, unit: '%', pass_rule: '<=', source: 'user_choice', note: 'generic placeholder' },
    frequency_band: { value: [49, 51], unit: 'Hz', pass_rule: 'within', source: 'code', cite: 'EU RfG' },
    co2: { value: null, unit: 't/yr', pass_rule: 'reported', source: 'user_choice', note: 'no CO₂ limit set in Goal' },
    cfe: { value: null, unit: '%', pass_rule: 'reported', source: 'user_choice', note: 'none' },
    cost_basis: { value: 2025, unit: 'EUR money year', pass_rule: 'reported', source: 'user_choice', note: 'finance' },
  },
}
const STATE: StudyBasisState = { basis: BASIS, default: true, problem: null, overridden: [] }

function refusal(message: string, status = 422) {
  return Object.assign(new Error('refused'), { response: { status, data: { detail: { message } } } })
}

function mount(readOnly = false) {
  useUIStore.setState({ currentProject: 'p', readOnly } as never)
  vi.spyOn(studyBasisApi, 'get').mockResolvedValue(STATE)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(<QueryClientProvider client={qc}><StudyBasisTable /></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('Expert study basis edits (40b S2b)', () => {
  it('offers Change on every criterion but the four set in Goal or finance settings', async () => {
    mount()
    await screen.findByTestId('study-basis-row-thd')
    expect(screen.getByTestId('study-basis-row-thd-change')).toBeTruthy()
    expect(screen.getByTestId('study-basis-row-frequency_band-change')).toBeTruthy()
    for (const id of ['availability', 'co2', 'cfe', 'cost_basis']) {
      expect(screen.queryByTestId(`study-basis-row-${id}-change`)).toBeNull()
    }
  })

  it('a viewer gets no Change buttons', async () => {
    mount(true)
    await screen.findByTestId('study-basis-row-thd')
    expect(screen.queryByTestId('study-basis-row-thd-change')).toBeNull()
    expect(screen.queryByTestId('study-basis-boundary-change')).toBeNull()
  })

  it('saves a value only with why, then closes', async () => {
    const put = vi.spyOn(studyBasisApi, 'putCriterion').mockResolvedValue(STATE)
    mount()
    fireEvent.click(await screen.findByTestId('study-basis-row-thd-change'))
    fireEvent.change(screen.getByTestId('study-basis-edit-thd-value'), { target: { value: '2.5' } })
    const save = screen.getByTestId('study-basis-edit-thd-save') as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.change(screen.getByTestId('study-basis-edit-thd-note'), { target: { value: " the DSO's allocation " } })
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    await waitFor(() => expect(put).toHaveBeenCalledWith('p', 'thd', 2.5, "the DSO's allocation"))
    await waitFor(() => expect(screen.queryByTestId('study-basis-row-thd-editor')).toBeNull())
  })

  it('a band takes both ends', async () => {
    const put = vi.spyOn(studyBasisApi, 'putCriterion').mockResolvedValue(STATE)
    mount()
    fireEvent.click(await screen.findByTestId('study-basis-row-frequency_band-change'))
    fireEvent.change(screen.getByTestId('study-basis-edit-frequency_band-high'), { target: { value: '' } })
    fireEvent.change(screen.getByTestId('study-basis-edit-frequency_band-note'), { target: { value: 'site' } })
    const save = screen.getByTestId('study-basis-edit-frequency_band-save') as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.change(screen.getByTestId('study-basis-edit-frequency_band-high'), { target: { value: '50.5' } })
    fireEvent.click(save)
    await waitFor(() => expect(put).toHaveBeenCalledWith('p', 'frequency_band', [49, 50.5], 'site'))
  })

  it('a refusal shows on the row, the criterion by its label, and the editor stays open', async () => {
    vi.spyOn(studyBasisApi, 'putCriterion').mockRejectedValue(refusal('criterion thd: the value is outside its range'))
    mount()
    fireEvent.click(await screen.findByTestId('study-basis-row-thd-change'))
    fireEvent.change(screen.getByTestId('study-basis-edit-thd-value'), { target: { value: '-1' } })
    fireEvent.change(screen.getByTestId('study-basis-edit-thd-note'), { target: { value: 'x' } })
    fireEvent.click(screen.getByTestId('study-basis-edit-thd-save'))
    const alert = await screen.findByTestId('study-basis-edit-thd-error')
    expect(alert.getAttribute('role')).toBe('alert')
    expect(alert.textContent).toBe('Voltage THD at the point of connection: the value is outside its range')
    expect(screen.getByTestId('study-basis-row-thd-editor')).toBeTruthy()
  })

  it('Cancel closes the editor without a write', async () => {
    const put = vi.spyOn(studyBasisApi, 'putCriterion')
    mount()
    fireEvent.click(await screen.findByTestId('study-basis-row-thd-change'))
    fireEvent.click(screen.getByTestId('study-basis-edit-thd-cancel'))
    expect(screen.queryByTestId('study-basis-row-thd-editor')).toBeNull()
    expect(put).not.toHaveBeenCalled()
  })

  it('the boundary saves assets one per line and the grid role, keeping the point of connection', async () => {
    const put = vi.spyOn(studyBasisApi, 'putBoundary').mockResolvedValue(STATE)
    mount()
    fireEvent.click(await screen.findByTestId('study-basis-boundary-change'))
    fireEvent.change(screen.getByTestId('study-basis-boundary-edit-out'), { target: { value: 'the grid\n\n the campus loop ' } })
    fireEvent.change(screen.getByTestId('study-basis-boundary-edit-role'), { target: { value: 'island' } })
    fireEvent.click(screen.getByTestId('study-basis-boundary-edit-save'))
    await waitFor(() => expect(put).toHaveBeenCalledWith('p', {
      ...BASIS.boundary, assets_out: ['the grid', 'the campus loop'], grid_role: 'island',
    }))
  })

  it('a busy or unreadable store is shown in its own words', () => {
    expect(refusalText(refusal('the solver settings cannot be read, so the study basis cannot read its settings', 409)))
      .toBe('The solver settings cannot be read, so the study basis cannot read its settings')
    expect(refusalText(new Error('network'))).toBe('The study basis could not be saved')
  })
})
