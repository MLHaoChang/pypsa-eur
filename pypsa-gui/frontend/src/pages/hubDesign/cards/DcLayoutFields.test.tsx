// DC 14 S4: the campus layout after creation: the Expert editor (one PUT with
// spec fields only, remove asks once) and the Guided summary with its jump.
import type React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DcLayoutFields, DcLayoutSummary } from './DcLayoutFields'

const campus = vi.hoisted(() => ({ setDcLoad: vi.fn() }))
vi.mock('../../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../../api/campusElectrical')>('../../../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../../../api/simulation', () => ({ resultsApi: results }))
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, readOnly: false }))
vi.mock('../../../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))
const nav = vi.hoisted(() => ({ openDcLayoutInExpert: vi.fn(), openCoolingPlant: vi.fn(), openCoolingPlantInExpert: vi.fn() }))
vi.mock('../../../layout/flowNavigation', () => nav)

const CLS = (mva: number, lv_kv: number, z_pct: number) => ({ count: null, mva, lv_kv, z_pct })
const LAYOUT = {
  classes: { compute: CLS(4, 0.48, 6), support: CLS(2, 0.415, 6), chillers: CLS(4, 4.16, 6), mechanical: CLS(1.5, 0.415, 5) },
  core: { classes: { support: CLS(2, 0.415, 6), mechanical: CLS(1.5, 0.415, 5) } },
  du_count: null, du_it_mw: null, feeder: { length_km: 0.3 },
  shares: { core_share: 0.1, chiller_share: 0.65, mech_share: 0.25 },
}
const RESOLVED = {
  du_count: 5, du_count_source: 'compute group', units: ['du01', 'du02', 'du03', 'du04', 'du05'],
  du: { compute: { count: 2, count_source: 'derived', demand_mw: 6.9 } }, core: {},
}
const SPEC = { phases: [{ cod: '2030-01-01', it_mw: 36 }], pue_at_design: 1.3 }

function renderIt(el: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{el}</QueryClientProvider>)
}
const withLayout = () => results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...SPEC, layout: LAYOUT }, layout: RESOLVED } })

beforeEach(() => {
  vi.clearAllMocks()
  ui.currentProject = 'Site A'
  ui.readOnly = false
  results.getEhTemplate.mockResolvedValue({ dc_load: { spec: SPEC } })
  campus.setDcLoad.mockResolvedValue({ spec: SPEC, series_changed: false })
})
afterEach(() => cleanup())

describe('DcLayoutFields (Expert)', () => {
  it('without a layout: one button turns it on with the defaults', async () => {
    renderIt(<DcLayoutFields />)
    await userEvent.click(await screen.findByTestId('dc-layout-turn-on'))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { layout: {} }))
    expect(screen.getByTestId('dc-layout-save-note').textContent).toBe(
      'Saving puts the campus study out of date. Draft the campus file again with “Draft again” under Campus file, then run the study.')
  })

  it('shows the stored values, derived counts greyed, and Save waits for an edit', async () => {
    withLayout()
    renderIt(<DcLayoutFields />)
    // The next step shows before any save, by the button.
    expect((await screen.findByTestId('dc-layout-save-note')).textContent).toMatch(/^Saving puts the campus study out of date\. /)
    const du = await screen.findByLabelText('Deployment units (DU)') as HTMLInputElement
    expect(du.value).toBe('')
    expect(du.placeholder).toBe('5')
    const count = screen.getByLabelText('Compute Transformers') as HTMLInputElement
    expect([count.value, count.placeholder]).toEqual(['', '2'])
    expect((screen.getByLabelText('Support (core unit) Impedance (%Z)') as HTMLInputElement).value).toBe('6')
    expect((screen.getByLabelText('Chillers share (%)') as HTMLInputElement).value).toBe('65')
    expect(screen.getByTestId('dc-layout-save').hasAttribute('disabled')).toBe(true)
    // Not the set-up's own "Save" in the same panel (UX (49) #2731).
    expect(screen.getByTestId('dc-layout-save').textContent).toBe('Save layout')
  })

  it('saves one patch of spec fields: entered values sent, derived counts absent', async () => {
    withLayout()
    renderIt(<DcLayoutFields />)
    await userEvent.type(await screen.findByLabelText('Deployment units (DU)'), '8')
    const mva = screen.getByLabelText('Chillers MVA')
    await userEvent.clear(mva)
    await userEvent.type(mva, '5')
    await userEvent.click(screen.getByTestId('dc-layout-save'))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledTimes(1))
    const body = campus.setDcLoad.mock.calls[0][1].layout
    expect(body.du_count).toBe(8)
    expect(body.classes.chillers).toEqual({ mva: 5, lv_kv: 4.16, z_pct: 6 })
    expect(JSON.stringify(body)).not.toMatch(/"count"|count_source|demand_mw|units/)
  })

  it('the hint follows an edited compute row, as the backend sizes N', async () => {
    withLayout()
    renderIt(<DcLayoutFields />)
    expect((await screen.findByTestId('dc-layout-du-hint')).textContent).toBe(
      'Suggested: 5, from 2 × 4 MVA of compute transformers per unit. Left blank, it is derived from the IT load.')
    await userEvent.type(screen.getByLabelText('Compute Transformers'), '3')
    expect(screen.getByTestId('dc-layout-du-hint').textContent).toMatch(/^Suggested: 4, from 3 × 4 MVA of compute/)
  })

  it('a bad value is named before sending', async () => {
    withLayout()
    renderIt(<DcLayoutFields />)
    const km = await screen.findByLabelText('Feeder length (km)')
    await userEvent.clear(km)
    await userEvent.type(km, '0')
    expect(screen.getByTestId('dc-layout-invalid').textContent).toBe('Feeder length (km): enter a number above 0.')
    expect(screen.getByTestId('dc-layout-save').hasAttribute('disabled')).toBe(true)
  })

  it('Remove layout asks once; Cancel keeps it, Remove sends null', async () => {
    withLayout()
    renderIt(<DcLayoutFields />)
    await userEvent.click(await screen.findByTestId('dc-layout-remove'))
    expect(screen.getAllByText('Remove the campus layout?').length).toBeGreaterThan(0)
    expect(screen.getAllByText('The schedule goes back to one row per transformer.').length).toBeGreaterThan(0)
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(campus.setDcLoad).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('dc-layout-remove'))
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { layout: null }))
  })

  it('a refusal opens with the section name, not the key', async () => {
    withLayout()
    campus.setDcLoad.mockRejectedValue({ response: { status: 422, data: { detail: {
      field: 'dc_load.layout', message: 'dc_load.layout: du01 compute: 8.2 MW exceeds 2 × 4 MVA × 0.95' } } } })
    renderIt(<DcLayoutFields />)
    await userEvent.type(await screen.findByLabelText('Deployment units (DU)'), '1')
    await userEvent.click(screen.getByTestId('dc-layout-save'))
    expect((await screen.findByTestId('dc-layout-refusal')).textContent).toMatch(/^Campus layout: /)
  })

  it('read-only: inputs and buttons are off', async () => {
    withLayout()
    ui.readOnly = true
    renderIt(<DcLayoutFields />)
    expect((await screen.findByLabelText('Deployment units (DU)')).hasAttribute('disabled')).toBe(true)
    expect(screen.getByTestId('dc-layout-remove').hasAttribute('disabled')).toBe(true)
    expect(screen.queryByTestId('dc-layout-save-note')).toBeNull()
  })
})

describe('DcLayoutSummary (Guided)', () => {
  it('reads N and the compute group, and jumps to Expert with a Back to the card', async () => {
    withLayout()
    renderIt(<DcLayoutSummary />)
    expect((await screen.findByTestId('dc-layout-summary')).textContent).toContain('5 DU · 2 × 4 MVA compute per unit')
    await userEvent.click(screen.getByTestId('dc-layout-edit-expert'))
    expect(nav.openDcLayoutInExpert).toHaveBeenCalledWith('Loads & demand')
  })
  it('says one block without a layout, and nothing on a project without a dc_load', async () => {
    renderIt(<DcLayoutSummary />)
    expect((await screen.findByTestId('dc-layout-summary')).textContent).toContain('one block')
    cleanup()
    results.getEhTemplate.mockResolvedValue({})
    renderIt(<DcLayoutSummary />)
    await waitFor(() => expect(results.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('dc-layout-summary')).toBeNull()
  })
})
