// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// Template-e2e 06: the backup inputs' one editing home is section 5.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { campusApi, type IslandConfig } from '../../../api/campusElectrical'
import { useUIStore } from '../../../store/uiStore'
import { BackupInputs } from './BackupInputs'

vi.mock('../../../api/campusElectrical', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, island: vi.fn(), patchIsland: vi.fn() } }
})

const CONFIG: IslandConfig = {
  units: {},
  requirements: {
    scenarios: ['ups_bridged'],
    sustained_h: { value: 4, source: 'assumed' },
    bridge_s: { value: 30, source: 'datasheet' },
    fuel_autonomy_h: { value: 48, source: 'datasheet' },
    genset_redundancy_n: { value: 1, source: 'datasheet' },
  },
}
const state = (config: IslandConfig | null) =>
  ({ config, revision: 'rev1', study: null, presets: [], services: [], warnings: [] }) as never

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(campusApi.island).mockResolvedValue(state(CONFIG))
  vi.mocked(campusApi.patchIsland).mockResolvedValue(state(CONFIG))
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><BackupInputs /></QueryClientProvider>)
}

describe('BackupInputs (section 5)', () => {
  it('sends a backup edit as plain numbers with the revision', async () => {
    const user = userEvent.setup()
    mount()
    await user.click(await screen.findByTestId('island-backup-edit'))
    const ups = screen.getByLabelText('UPS bridge (s)')
    await user.clear(ups)
    await user.type(ups, '60')
    await user.click(screen.getByTestId('island-backup-save'))
    await waitFor(() => expect(campusApi.patchIsland).toHaveBeenCalledWith(
      'Demo', { requirements: { bridge_s: 60 } }, 'rev1'))
  })

  it('refuses a negative backup number with a sentence opening with its name', async () => {
    const user = userEvent.setup()
    mount()
    await user.click(await screen.findByTestId('island-backup-edit'))
    const fuel = screen.getByLabelText('Fuel autonomy (h)')
    await user.clear(fuel)
    await user.type(fuel, '-2')
    expect(screen.getByRole('alert').textContent).toBe('Fuel autonomy: -2 is below 0.')
    expect((screen.getByTestId('island-backup-save') as HTMLButtonElement).disabled).toBe(true)
  })

  it('an emptied field brings "not set" back where that has a rule of its own, and only there', async () => {
    const user = userEvent.setup()
    vi.mocked(campusApi.island).mockResolvedValue(state({ ...CONFIG, requirements: { ...CONFIG.requirements,
      scenarios: ['seamless'], island_loss_mw: { value: 0.5, source: 'datasheet' } } }))
    mount()
    expect((await screen.findByTestId('island-backup-source-battery_reserve_s')).textContent).toMatch(
      /^Battery must last after an outage \(s\): — not set: the longer of two times is used/)
    await user.click(screen.getByTestId('island-backup-edit'))
    const saveButton = screen.getByTestId('island-backup-save') as HTMLButtonElement
    const battery = screen.getByLabelText('Battery must last after an outage (s)')
    await user.type(battery, '0')
    expect(screen.getByRole('alert').textContent).toBe('Battery must last after an outage: enter a number above 0, or leave it empty.')
    await user.clear(battery)                      // it was not set: nothing to save
    expect(screen.queryByRole('alert')).toBeNull()
    expect(saveButton.disabled).toBe(true)
    await user.clear(screen.getByLabelText('Losses of the island (MW)'))
    await user.click(saveButton)
    await waitFor(() => expect(campusApi.patchIsland).toHaveBeenCalledWith(
      'Demo', { requirements: { island_loss_mw: null } }, 'rev1'))
    await user.click(await screen.findByTestId('island-backup-edit'))
    await user.clear(screen.getByLabelText('UPS bridge (s)'))
    expect(screen.getByRole('alert').textContent).toBe('UPS bridge: enter a number.')
  })

  it('says whether the fuel pipeline holds, and saves the box ticked or cleared', async () => {
    const user = userEvent.setup()
    const NAME = 'The fuel pipeline holds during a grid outage (without this, fuel by pipeline is not checked)'
    mount()
    const said = await screen.findByTestId('island-backup-source-fuel_pipeline_holds')
    expect(said.textContent).toBe('The fuel pipeline holds during a grid outage: no (fuel by pipeline is not checked)')
    await user.click(screen.getByTestId('island-backup-edit'))
    const saveButton = screen.getByTestId('island-backup-save') as HTMLButtonElement
    await user.click(screen.getByLabelText(NAME))
    await user.click(screen.getByLabelText(NAME))   // back as it was: nothing to save
    expect(saveButton.disabled).toBe(true)
    await user.click(screen.getByLabelText(NAME))
    vi.mocked(campusApi.patchIsland).mockResolvedValue(
      state({ ...CONFIG, requirements: { ...CONFIG.requirements, fuel_pipeline_holds: true } }))
    await user.click(saveButton)
    await waitFor(() => expect(campusApi.patchIsland).toHaveBeenLastCalledWith(
      'Demo', { requirements: { fuel_pipeline_holds: true } }, 'rev1'))
    await waitFor(() => expect(screen.getByTestId('island-backup-source-fuel_pipeline_holds').textContent)
      .toBe('The fuel pipeline holds during a grid outage: yes'))
    await user.click(await screen.findByTestId('island-backup-edit'))
    await user.click(screen.getByLabelText(NAME))
    await user.click(screen.getByTestId('island-backup-save'))
    await waitFor(() => expect(campusApi.patchIsland).toHaveBeenLastCalledWith(
      'Demo', { requirements: { fuel_pipeline_holds: false } }, 'rev1'))
  })

  it('refuses a delivery time of 0, as the file does', async () => {
    const user = userEvent.setup()
    mount()
    await user.click(await screen.findByTestId('island-backup-edit'))
    await user.type(screen.getByLabelText('Time until a fuel delivery (h)'), '0')
    expect(screen.getByRole('alert').textContent).toBe('Time until a fuel delivery: enter a number above 0, or leave it empty.')
    expect((screen.getByTestId('island-backup-save') as HTMLButtonElement).disabled).toBe(true)
  })

  it('takes the fuel tank in MWh, or in m³ of diesel with the conversion shown', async () => {
    const user = userEvent.setup()
    const withTank = state({ ...CONFIG, requirements: { ...CONFIG.requirements, fuel_tank_mwh: { value: 570, source: 'assumed' } } })
    vi.mocked(campusApi.island).mockResolvedValue(withTank)
    mount()
    await user.click(await screen.findByTestId('island-backup-edit'))
    const unit = screen.getByLabelText('Unit of the fuel tank')
    const m3 = () => screen.getByLabelText('Fuel tank on site (m³ of diesel)') as HTMLInputElement
    const mwh = () => screen.getByLabelText('Fuel tank on site (MWh)') as HTMLInputElement
    // The unit converts the number and changes nothing that is saved.
    await user.selectOptions(unit, 'm³ of diesel')
    expect(m3().value).toBe('57')
    expect((screen.getByTestId('island-backup-save') as HTMLButtonElement).disabled).toBe(true)
    await user.selectOptions(unit, 'MWh')
    expect(mwh().value).toBe('570')
    // A number just typed is converted too, and an empty field stays empty.
    await user.clear(mwh())
    await user.selectOptions(unit, 'm³ of diesel')
    expect(m3().value).toBe('')
    await user.type(m3(), '57.3')
    expect(screen.getByTestId('island-backup-tank-converted').textContent).toBe('57.3 m³ of diesel = 573 MWh '
      + '(10 MWh per m³, the lower heating value; the generators’ efficiency has to be on the same basis). '
      + 'Enter only what can be used.')
    await user.click(screen.getByTestId('island-backup-save'))
    await waitFor(() => expect(campusApi.patchIsland).toHaveBeenCalledWith(
      'Demo', { requirements: { fuel_tank_mwh: 573 } }, 'rev1'))
  })

  it('says which generators the tank serves, once a size is there', async () => {
    const user = userEvent.setup()
    const USE = 'Not used. Your generators run on gas, which counts as a supply line.'
    const withUse = (requirements: object) => ({ ...(state({ ...CONFIG,
      requirements: { ...CONFIG.requirements, ...requirements } }) as object), fuel_tank_use: USE }) as never
    vi.mocked(campusApi.island).mockResolvedValue(withUse({}))
    mount()
    await user.click(await screen.findByTestId('island-backup-edit'))
    expect(screen.queryByTestId('island-backup-tank-use-note')).toBeNull()
    await user.type(screen.getByLabelText('Fuel tank on site (MWh)'), '6')
    expect(screen.getByTestId('island-backup-tank-use-note').textContent).toBe(`Fuel tank on site: ${USE}`)
    cleanup()
    vi.mocked(campusApi.island).mockResolvedValue(withUse({ fuel_tank_mwh: { value: 600, source: 'datasheet' } }))
    mount()
    expect((await screen.findByTestId('island-backup-tank-use')).textContent).toContain(USE)
  })

  it('is absent when the project has no island config', async () => {
    vi.mocked(campusApi.island).mockResolvedValue(state(null))
    mount()
    await waitFor(() => expect(campusApi.island).toHaveBeenCalled())
    expect(screen.queryByTestId('backup-inputs')).toBeNull()
  })
})
