import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { focusGridCodeSelect, GridCodeSelect, gridCodeSourceLine, limitsTag } from './GridCodeSelect'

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
      .toBe('5 deliverables recorded are kept. They show again if you switch back.')
  })

  it('the kept line goes once SAGC/TRGC is in force again', async () => {
    camp.gridCodeSetting.mockResolvedValue(SAGC)
    camp.setGridCodeSetting.mockResolvedValueOnce(EU).mockResolvedValueOnce(SAGC)
    gc.state.mockResolvedValue({ kept: 2 })
    renderSelect()
    const pick = await screen.findByLabelText('Grid code') as HTMLSelectElement
    await waitFor(() => expect(pick.disabled).toBe(false))
    await waitFor(() => expect(gc.state).toHaveBeenCalled())
    await userEvent.selectOptions(pick, 'eu_rfg_dcc_ce')
    await screen.findByTestId('grid-code-kept')
    await waitFor(() => expect(pick.disabled).toBe(false))
    await userEvent.selectOptions(pick, 'sagc_assumed')
    await waitFor(() => expect(screen.queryByTestId('grid-code-kept')).toBeNull())
  })

  it('says where the grid code came from', () => {
    expect(gridCodeSourceLine({ source: 'set', title: 'EU RfG', missing: false, unreadable: null })).toBe('Set for this project')
    expect(gridCodeSourceLine({ source: 'last_run', title: 'EU RfG', missing: false, unreadable: null })).toBe('Taken from the last study run')
    expect(gridCodeSourceLine({ source: 'default', title: 'EU RfG', missing: false, unreadable: null })).toBe('Default: EU RfG')
    expect(gridCodeSourceLine({ source: 'set', title: 'ksa', missing: true, unreadable: null })).toBe('Set for this project, but no longer found')
    expect(gridCodeSourceLine({ source: 'set', title: null, missing: true, unreadable: 'The setting cannot be read.' }))
      .toBe('The setting cannot be read.')
  })

  it('the Guided and Expert instances share one value', async () => {
    camp.gridCodeSetting.mockResolvedValue(EU)
    camp.setGridCodeSetting.mockResolvedValue(SAGC)
    gc.state.mockResolvedValue({ kept: 0 })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><GridCodeSelect name="P" /><GridCodeSelect name="P" /></QueryClientProvider>)
    await waitFor(() => expect(screen.getAllByLabelText('Grid code').every(p => !(p as HTMLSelectElement).disabled)).toBe(true))
    const [a, b] = screen.getAllByLabelText('Grid code') as HTMLSelectElement[]
    await userEvent.selectOptions(a, 'sagc_assumed')
    await waitFor(() => expect(b.value).toBe('sagc_assumed'))
    // the assumed tag stays on screen: the chosen option's title carries it
    expect(b.selectedOptions[0].textContent).toBe('SAGC (limits assumed)')
    expect(camp.setGridCodeSetting).toHaveBeenCalledTimes(1)
    // the closed select clips the title, so the source line repeats what the limits rest on
    for (const line of screen.getAllByTestId('grid-code-source'))
      expect(line.textContent).toBe('Set for this project · limits assumed')
  })

  it('says what the limits rest on when they are not the code itself', () => {
    expect(limitsTag('SAGC (Saudi Arabian Grid Code), limits assumed until the code is uploaded'))
      .toBe('limits assumed until the code is uploaded')
    expect(limitsTag('Generic assumed limits (placeholder until a real grid code is supplied)')).toBe('limits assumed')
    expect(limitsTag('EU RfG (2016/631) and DCC (2016/1388), Continental Europe')).toBeNull()
    expect(limitsTag('KSA upload', true)).toBe('limits unconfirmed')
    expect(limitsTag(null)).toBeNull()
  })

  it('a tracker from before the setting says a set grid code ends it and keeps the records', async () => {
    camp.gridCodeSetting.mockResolvedValue({ ...SAGC, source: 'default' })
    gc.state.mockResolvedValue({ basis: 'legacy_tracker', kept: 3 })
    renderSelect()
    expect((await screen.findByTestId('grid-code-legacy')).textContent)
      .toBe('The TRGC chain kept from before the grid code was a project setting ends when you set one here. The 3 deliverables recorded stay kept.')
  })

  it('no legacy line once the tracker rests on the grid code', async () => {
    camp.gridCodeSetting.mockResolvedValue(SAGC)
    gc.state.mockResolvedValue({ basis: 'grid_code', kept: 3 })
    renderSelect()
    await waitFor(() => expect(gc.state).toHaveBeenCalled())
    await screen.findByTestId('grid-code-source')
    expect(screen.queryByTestId('grid-code-legacy')).toBeNull()
  })

  it('a focus request waits until the select is usable, then focuses it', async () => {
    camp.gridCodeSetting.mockResolvedValue(EU)
    gc.state.mockResolvedValue({ kept: 0 })
    focusGridCodeSelect()
    renderSelect()
    const pick = await screen.findByLabelText('Grid code') as HTMLSelectElement
    await waitFor(() => expect(document.activeElement).toBe(pick))
    // taken once: a later mount does not steal focus
    pick.blur()
    renderSelect()
    await waitFor(() => expect(screen.getAllByLabelText('Grid code')).toHaveLength(2))
    expect(document.activeElement).not.toBe(pick)
  })
})
