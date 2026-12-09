import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { GridCodeSelect, gridCodeSourceLine } from './GridCodeSelect'

const camp = vi.hoisted(() => ({ gridCodeSetting: vi.fn(), setGridCodeSetting: vi.fn(), gridCodes: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: camp }
})
const gc = vi.hoisted(() => ({ state: vi.fn() }))
vi.mock('../api/gridCompliance', async () => {
  const real = await vi.importActual<typeof import('../api/gridCompliance')>('../api/gridCompliance')
  return { ...real, gridComplianceApi: gc }
})

const SAGC = { id: 'sagc_assumed', title: 'SAGC (limits assumed)', source: 'set' as const, missing: false, unreadable: null, process: 'trgc', trgc: true }
const EU = { id: 'eu_rfg_dcc_ce', title: 'EU RfG', source: 'set' as const, missing: false, unreadable: null, process: null, trgc: false }

function renderSelect() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><GridCodeSelect name="P" /></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  camp.gridCodes.mockResolvedValue({
    shipped: { eu_rfg_dcc_ce: 'EU RfG', sagc_assumed: 'SAGC (limits assumed)' },
    published: [], drafts: [], documents: [], extraction_available: false,
  })
})

describe('GridCodeSelect (GRID-04)', () => {
  it('lists titles, never ids, and writes the project setting at once', async () => {
    camp.gridCodeSetting.mockResolvedValue(SAGC)
    camp.setGridCodeSetting.mockResolvedValue(EU)
    gc.state.mockResolvedValue({ kept: 0 })
    renderSelect()
    const pick = await screen.findByLabelText('Grid code') as HTMLSelectElement
    await waitFor(() => expect(pick.disabled).toBe(false))
    expect(Array.from(pick.options).map(o => o.textContent)).toEqual(['EU RfG', 'SAGC (limits assumed)'])
    await userEvent.selectOptions(pick, 'eu_rfg_dcc_ce')
    await waitFor(() => expect(camp.setGridCodeSetting).toHaveBeenCalledWith('P', 'eu_rfg_dcc_ce'))
    expect(screen.queryByTestId('grid-code-kept')).toBeNull()
  })

  it('switching away from SAGC/TRGC with records says they are kept', async () => {
    camp.gridCodeSetting.mockResolvedValue(SAGC)
    camp.setGridCodeSetting.mockResolvedValue(EU)
    gc.state.mockResolvedValue({ kept: 5 })
    renderSelect()
    const pick = await screen.findByLabelText('Grid code') as HTMLSelectElement
    await waitFor(() => expect(pick.disabled).toBe(false))
    await waitFor(() => expect(gc.state).toHaveBeenCalled())
    await userEvent.selectOptions(pick, 'eu_rfg_dcc_ce')
    expect((await screen.findByTestId('grid-code-kept')).textContent)
      .toBe('5 deliverables recorded are kept; they show again if you switch back.')
  })

  it('says where the grid code came from', () => {
    expect(gridCodeSourceLine({ source: 'set', title: 'EU RfG', missing: false, unreadable: null })).toBe('Set for this project')
    expect(gridCodeSourceLine({ source: 'last_run', title: 'EU RfG', missing: false, unreadable: null })).toBe('Taken from the last study run')
    expect(gridCodeSourceLine({ source: 'default', title: 'EU RfG', missing: false, unreadable: null })).toBe('Default: EU RfG')
    expect(gridCodeSourceLine({ source: 'set', title: 'ksa', missing: true, unreadable: null })).toBe('Set for this project, but no longer found')
    expect(gridCodeSourceLine({ source: 'set', title: null, missing: true, unreadable: 'The setting cannot be read.' }))
      .toBe('The setting cannot be read.')
  })
})
