// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosHeaders } from 'axios'
import { beforeEach, expect, it, vi } from 'vitest'
import { networkApi } from '../../../api/network'
import { simulationApi } from '../../../api/simulation'
import { useUIStore } from '../../../store/uiStore'
import { StepDrafts, StepDraftScope } from '../shell/stepDraft'
import { GuidedYears } from './GuidedYears'
import { typedNumber } from './LoadTable'

vi.mock('../../../api/network')
vi.mock('../../../api/simulation')

const periods = [2030, 2035, 2040]
const config = {
  multi_investment_periods: true,
  load_scalers: { 2035: 1.25 },
  load_scalers_by_carrier: { hydrogen: { 2040: 1.2 } },
} as unknown as Awaited<ReturnType<typeof simulationApi.getSolverConfig>>
const load = (name: string, p_set: number) => ({ name, bus: 'Example bus', carrier: 'AC', p_set, q_set: 0, sign: -1 })

beforeEach(() => {
  vi.resetAllMocks()
  useUIStore.setState({
    currentProject: 'Example site', lastProjectId: 'example-id', readOnly: false,
    projectMismatch: null, projectSwitchInProgress: false,
  })
  vi.mocked(networkApi.getInvestmentPeriods).mockResolvedValue({ periods, weightings: [] })
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 6), load('Example cooling', 4)])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({
    'Example IT': { has_profile: false, section: 'electricity', bus: 'Example bus' },
    'Example cooling': { has_profile: false, section: 'electricity', bus: 'Example bus' },
  })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue({ index: [], columns: [], data: [] })
  vi.mocked(networkApi.getBuses).mockResolvedValue([
    { name: 'Example bus', carrier: 'AC', unit: 'MW', v_nom: 10, x: 0, y: 0, country: '', control: '', sub_network: '' },
  ])
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue(config)
})

function open(readOnly?: string, onCalculationSettings?: () => void) {
  const onOpenLoad = vi.fn()
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={query}>
    <GuidedYears onNext={vi.fn()} onOpenLoad={onOpenLoad} readOnly={readOnly} onCalculationSettings={onCalculationSettings} />
  </QueryClientProvider>)
  return { user: userEvent.setup(), onOpenLoad }
}

it.each([
  // Bus and load rows from the shipped staged concentrator and ammonia templates.
  { name: 'site', carrier: 'AC', unit: '', v_nom: 33, loadName: 'site_services', pSet: 3, hasProfile: false, rateUnit: 'MW', group: 'electricity' },
  { name: 'concentrate', carrier: 'concentrate', unit: 't', v_nom: 1, loadName: 'shipments', pSet: 0, hasProfile: true, rateUnit: 't/h', group: 'concentrate' },
  { name: 'nh3', carrier: 'NH3', unit: 'MWh', v_nom: 1, loadName: 'nh3_delivery', pSet: 0, hasProfile: true, rateUnit: 'MW', group: 'nh3' },
])('shows $rateUnit for the shipped $name bus with stored unit "$unit"', async ({ name, carrier, unit, v_nom, loadName, pSet, hasProfile, rateUnit, group }) => {
  vi.mocked(networkApi.getBuses).mockResolvedValue([
    { name, carrier, unit, v_nom, x: 0, y: 0, country: '', control: 'PQ', sub_network: '' },
  ])
  const templateLoad = { ...load(loadName, pSet), bus: name, carrier, active: true }
  vi.mocked(networkApi.getLoads).mockResolvedValue([templateLoad])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({
    [loadName]: hasProfile
      ? { has_profile: true, section: 'other', bus: name, rows: 4, start: null, end: null, mean: 3, peak: 8, sum: 12 }
      : { has_profile: false, section: 'electricity', bus: name },
  })
  if (hasProfile) {
    vi.mocked(networkApi.getTimeseries).mockResolvedValue(hourlySeries([loadName], periods, [[8], [9], [10]]))
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({
      ...config, load_scalers_by_carrier: { [group]: { 2035: 2 } },
    })
  }
  open()
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: `Total ${group}, 2030, ${rateUnit}` })
  expect(total.value).toBe(hasProfile ? '8' : String(pSet))
  expect(total.readOnly).toBe(hasProfile)
  if (hasProfile) {
    const delivery = screen.getByRole<HTMLInputElement>('textbox', { name: `${loadName}, 2035, ${rateUnit}` })
    expect(delivery.value).toBe('18')
    expect(delivery.readOnly).toBe(true)
  }
  expect(screen.getByRole('figure', { name: `Load by planning year for ${group} (${rateUnit})` })).toBeTruthy()
})

function showOneSwitchedOffLoad() {
  const off = { ...load('Example cooling', 5), active: false }
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 3), off])
}

it('shows a switched-off 5 MW row without counting it in the 3 MW total, share or chart stack', async () => {
  showOneSwitchedOffLoad()
  const { user, onOpenLoad } = open()
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2030, MW' })
  expect(total.value).toBe('3')
  const chart = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  expect(chart.querySelectorAll('[data-bar-part]')).toHaveLength(periods.length)
  expect(within(chart).queryByText('Example cooling')).toBeNull()
  const activeRow = screen.getByRole('button', { name: 'Example IT' }).closest('tr')!
  expect(within(activeRow).getAllByText('100% of load')).toHaveLength(periods.length)
  const inactive = screen.getByRole('button', { name: 'Example cooling' })
  const inactiveRow = inactive.closest('tr')!
  expect(within(inactiveRow).getByText('Switched off')).toBeTruthy()
  expect(within(inactiveRow).queryByText(/% of load/)).toBeNull()
  expect(within(inactiveRow).queryByRole('textbox')).toBeNull()
  await user.click(inactive)
  expect(onOpenLoad).toHaveBeenCalledExactlyOnceWith('Example cooling')
})

it('saves a factor of 4 and reads back 12 MW when 3 MW is active and 5 MW is switched off', async () => {
  showOneSwitchedOffLoad()
  vi.mocked(simulationApi.updateSolverConfig).mockImplementationOnce(async body => {
    const updated = { ...config, ...body }
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue(updated)
    return updated
  })
  const { user } = open()
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2030, MW' })
  await user.clear(total)
  await user.type(total, '12{Enter}')
  await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledExactlyOnceWith({
    load_scalers_by_carrier: { hydrogen: { 2040: 1.2 }, electrical: { 2030: 4 } },
  }))
  await waitFor(() => expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2030, MW' }).value).toBe('12'))
  expect(total.value).toBe('12')
})

it('keeps switched-off loads visible when they are the only loads', async () => {
  const off = { ...load('Example cooling', 5), active: false }
  vi.mocked(networkApi.getLoads).mockResolvedValue([off])
  open()
  expect(await screen.findByText('Switched off')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Example cooling' })).toBeTruthy()
  expect(screen.queryByRole('figure')).toBeNull()
  expect(screen.queryByRole('textbox', { name: 'Total electricity, 2030, MW' })).toBeNull()
})

it('refuses to rescale after a switched-off load becomes active during an edit', async () => {
  showOneSwitchedOffLoad()
  const { user } = open()
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2030, MW' })
  await user.clear(total)
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 3), load('Example cooling', 5)])
  await user.type(total, '12{Enter}')
  expect(await screen.findByText(/settings changed while this edit was open/i)).toBeTruthy()
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

it('shows the server’s one-year weight after adding a year between two ten-year periods', async () => {
  vi.mocked(networkApi.getInvestmentPeriods).mockResolvedValue({
    periods: [2030, 2040],
    weightings: [{ period: 2030, years: 10, objective: 1 }, { period: 2040, years: 10, objective: 0.9 }],
  })
  vi.mocked(networkApi.setInvestmentPeriods).mockImplementationOnce(async () => {
    vi.mocked(networkApi.getInvestmentPeriods).mockResolvedValue({
      periods,
      weightings: [{ period: 2040, years: 10, objective: 0.9 }, { period: 2035, years: 1, objective: 1 }, { period: 2030, years: 10, objective: 1 }],
    })
    return { data: { count: periods.length }, status: 200, statusText: 'OK', headers: {}, config: { headers: new AxiosHeaders() } }
  })
  const onCalculationSettings = vi.fn()
  const { user } = open(undefined, onCalculationSettings)
  const input = await screen.findByRole('textbox', { name: 'Add a year' })
  await user.type(input, '2035')
  await user.click(screen.getByRole('button', { name: 'Add year' }))
  expect(networkApi.setInvestmentPeriods).toHaveBeenCalledExactlyOnceWith({ periods })
  expect(await screen.findByText('2035 counts for 1 year.')).toBeTruthy()
  expect(screen.getByText('2030 counts for 10 years.')).toBeTruthy()
  expect(screen.getByText('2040 counts for 10 years.')).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Calculation settings' }))
  expect(onCalculationSettings).toHaveBeenCalledOnce()
  expect(networkApi.updateInvestmentPeriodWeightings).not.toHaveBeenCalled()
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

it('writes one carrier map and reads the saved factor back while individual loads stay read-only', async () => {
  const latest = { ...config, load_scalers_by_carrier: { hydrogen: { 2040: 1.4 } } }
  const updated = { ...latest, load_scalers_by_carrier: { ...latest.load_scalers_by_carrier, electrical: { 2035: 1 } } }
  vi.mocked(simulationApi.updateSolverConfig).mockImplementationOnce(async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue(updated)
    return updated
  })
  const { user, onOpenLoad } = open()
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' })
  expect(total.value).toBe('12.5')
  const chart = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  expect(within(chart).getByText('12.5 MW')).toBeTruthy()
  const row = screen.getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2035, MW' })
  expect(row.readOnly).toBe(true)
  await user.click(screen.getByRole('button', { name: 'Example IT' }))
  expect(onOpenLoad).toHaveBeenCalledExactlyOnceWith('Example IT')
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue(latest)
  await user.clear(total)
  await user.type(total, '10{Enter}')
  await user.tab()
  await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledExactlyOnceWith({
    load_scalers_by_carrier: { hydrogen: { 2040: 1.4 }, electrical: { 2035: 1 } },
  }))
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
  await waitFor(() => expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2035, MW' }).value).toBe('6'))
  expect(within(chart).queryByText('12.5 MW')).toBeNull()
})

it('announces affected values before removal and leaves the table when the server refuses', async () => {
  vi.mocked(networkApi.setInvestmentPeriods).mockRejectedValueOnce({
    response: { data: { detail: { message: 'Example years refused' } } },
  })
  const { user } = open()
  await user.click(await screen.findByRole('button', { name: 'Remove 2035' }))
  const dialog = screen.getByRole('dialog', { name: 'Remove a planning year?' })
  expect(within(dialog).getByText(/Example IT.*2035.*7.5.*MW/)).toBeTruthy()
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
  await user.click(within(dialog).getByRole('button', { name: 'Remove year' }))
  expect(await screen.findByText('Example years refused')).toBeTruthy()
  expect(networkApi.setInvestmentPeriods).toHaveBeenCalledExactlyOnceWith({ periods: [2030, 2040] })
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' }).value).toBe('12.5')
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

it('refuses an edit if the displayed carrier factor has changed meanwhile', async () => {
  const { user } = open()
  const total = await screen.findByRole('textbox', { name: 'Total electricity, 2035, MW' })
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({
    ...config, load_scalers_by_carrier: { ...config.load_scalers_by_carrier, electrical: { 2035: 1.4 } },
  })
  await user.clear(total)
  await user.type(total, '11{Enter}')
  expect(await screen.findByText(/settings changed while this edit was open/i)).toBeTruthy()
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

it('does not write in view only or imply that profiled loads have a known coincident peak', async () => {
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({
    'Example IT': { has_profile: true, section: 'electricity', bus: 'Example bus', rows: 4, start: null, end: null, mean: 3, peak: 8, sum: 12 },
    'Example cooling': { has_profile: false, section: 'electricity', bus: 'Example bus' },
  })
  open('Example view only')
  expect((await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' })).value).toBe('')
  expect(screen.getByRole('status').textContent).toBe('Example view only')
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

function hourlyProfile(rows: number, bus = 'Example bus') {
  return { has_profile: true, section: 'electricity', bus, rows, start: null, end: null, mean: 0, peak: 0, sum: 0 } as const
}

function hourlySeries(columns: string[], years: readonly number[], data: (number | null)[][]) {
  return {
    index: years.map(() => '2012-01-01T00:00:00'), columns, periods: years, data,
  } as unknown as Awaited<ReturnType<typeof networkApi.getTimeseries>>
}

it('uses each staged period’s own hourly peak and leaves a missing year unknown', async () => {
  vi.mocked(networkApi.getInvestmentPeriods).mockResolvedValue({ periods: [2027, 2030, 2035, 2040], weightings: [] })
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ ...config, load_scalers: {} })
  vi.mocked(networkApi.getLoads).mockResolvedValue([{ ...load('it_load', 0), p_set_peak: 37.5 }])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ it_load: hourlyProfile(6) })
  const wire = {
    columns: ['it_load'], periods: [2027, 2027, 2030, 2030, 2035, 2035],
    index: ['00', '01', '00', '01', '00', '01'].map(hour => `2012-01-01T${hour}:00:00`),
    data: [[12], [12.5], [25], [24], [36], [37.5]],
  }
  vi.mocked(networkApi.getTimeseries).mockResolvedValue(wire)
  const { user } = open()
  const row = (await screen.findByRole('button', { name: 'it_load' })).closest('tr')!
  expect(within(row).getByText('12.5 MW')).toBeTruthy()
  for (const [year, peak] of [[2027, '12.5'], [2030, '25'], [2035, '37.5']] as const) {
    expect(within(row).getByRole<HTMLInputElement>('textbox', { name: `it_load, ${year}, MW` }).value).toBe(peak)
    expect(screen.getByRole<HTMLInputElement>('textbox', { name: `Total electricity, ${year}, MW` }).value).toBe(peak)
  }
  const missing = within(row).getByRole<HTMLInputElement>('textbox', { name: 'it_load, 2040, MW' })
  expect(missing.value).toBe('')
  expect(missing.placeholder).toBe('Has hourly values')
  const chart = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  for (const peak of ['12.5 MW', '25 MW', '37.5 MW', 'Has hourly values']) {
    expect(within(chart).getAllByText(peak).length).toBeGreaterThan(0)
  }
  await user.click(screen.getByRole('button', { name: 'Remove 2027' }))
  const confirmation = screen.getByRole('dialog', { name: 'Remove a planning year?' })
  expect(within(confirmation).getByText('it_load (highest load), 2027 — 12.5 MW')).toBeTruthy()
  await user.click(within(confirmation).getByRole('button', { name: 'Cancel' }))
  await user.click(screen.getByRole('button', { name: 'Remove 2040' }))
  expect(within(screen.getByRole('dialog')).getByText('it_load (highest load), 2040 — Has hourly values')).toBeTruthy()
  expect(networkApi.getTimeseries).toHaveBeenCalledExactlyOnceWith('loads', 'p_set', ['it_load'])
})

it('shows Hospital template peaks with the applicable factor and keeps them read-only', async () => {
  // These bus, load, and profile rows come from the shipped eh_microgrid template.
  const hospital = { ...load('hospital_load', 0), bus: 'hospital', active: true, p_set_peak: 1.7 }
  const residential = { ...load('residential', 0), bus: 'island', active: true, p_set_peak: 7.5 }
  vi.mocked(networkApi.getLoads).mockResolvedValue([residential, hospital])
  vi.mocked(networkApi.getBuses).mockResolvedValue([hospital.bus, residential.bus].map(name => ({
    name, carrier: 'AC', unit: '', v_nom: 11, x: 0, y: 0, country: '', control: 'PQ', sub_network: '',
  })))
  const profile = { ...hourlyProfile(168), start: '2030-07-01T00:00:00', end: '2030-07-07T23:00:00' }
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({
    hospital_load: { ...profile, bus: hospital.bus, mean: 1.5, peak: 1.7, sum: 252 },
    residential: { ...profile, bus: residential.bus, mean: 4.818165014, peak: 7.5, sum: 809.451722352 },
  })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue(hourlySeries(
    ['residential', 'hospital_load'], periods, periods.map(() => [7.5, 1.7]),
  ))
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({
    ...config, load_scalers_by_carrier: { electrical: { 2035: 2, 2040: 0 } },
  })
  const { user } = open()
  const peak = await screen.findByRole<HTMLInputElement>('textbox', { name: 'hospital_load, 2035, MW' })
  const row = peak.closest('tr')!
  expect(within(row).getByText('Highest load')).toBeTruthy()
  expect(within(row).getByText('1.7 MW')).toBeTruthy()
  expect(peak.value).toBe('3.4')
  expect(peak.readOnly).toBe(true)
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'hospital_load, 2040, MW' }).value).toBe('0')

  const total = screen.getByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' })
  const totalRow = total.closest('tr')!
  expect(total.value).toBe('18.4')
  expect(total.readOnly).toBe(true)
  expect(within(totalRow).getByText('9.2 MW')).toBeTruthy()
  expect(within(totalRow).getByText(/highest loads may occur at different times/i)).toBeTruthy()
  expect(within(row).queryByText(/% of load/)).toBeNull()
  const chart = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  expect(within(chart).getByText('18.4 MW (sum of highest loads)')).toBeTruthy()
  expect(within(chart).getAllByText('hospital_load (highest load)')).toHaveLength(periods.length)
  expect(chart.querySelectorAll('[data-bar-part]')).toHaveLength(2 * periods.length)
  await user.type(peak, '4{Enter}')
  await user.type(total, '20{Enter}')
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
  expect(peak.value).toBe('3.4')
  expect(total.value).toBe('18.4')

  await user.click(screen.getByRole('button', { name: 'Remove 2035' }))
  const confirmation = screen.getByRole('dialog', { name: 'Remove a planning year?' })
  expect(within(confirmation).getByText('hospital_load (highest load), 2035 — 3.4 MW')).toBeTruthy()
})

it.each([
  { supplied: 0, rows: 4, shown: '0', today: '0 MW' },
  { supplied: undefined, rows: 4, shown: '', today: 'Has hourly values' },
  { supplied: null, rows: 4, shown: '', today: 'Has hourly values' },
  { supplied: Infinity, rows: 4, shown: '', today: 'Has hourly values' },
  { supplied: 0, rows: 0, shown: '', today: 'Has hourly values' },
])('distinguishes true zero from unavailable hourly peaks ($supplied, $rows samples)', async ({ supplied, rows, shown, today }) => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([{ ...load('Example IT', 0), p_set_peak: supplied }])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Example IT': hourlyProfile(rows) })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue(hourlySeries(
    ['Example IT'], periods, periods.map(() => [supplied ?? null]),
  ))
  open()
  const row = (await screen.findByRole('button', { name: 'Example IT' })).closest('tr')!
  const input = within(row).getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2035, MW' })
  expect(input.value).toBe(shown)
  expect(input.readOnly).toBe(true)
  expect(within(row).getByText(today)).toBeTruthy()
  const chart = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  if (shown) {
    expect(chart.querySelectorAll('[data-bar-value]')).toHaveLength(periods.length)
  } else {
    expect(input.placeholder).toBe('Has hourly values')
    expect(chart.querySelector('[data-bar-value]')).toBeNull()
    expect(within(chart).getAllByText('Has hourly values')).toHaveLength(periods.length)
    expect(within(chart).queryByText('Not set')).toBeNull()
  }
})

it('does not introduce a partial stack when one known hourly peak has no matching figure', async () => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([
    { ...load('Example IT', 0), p_set_peak: 3 }, { ...load('Example cooling', 0), p_set_peak: null },
  ])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Example IT': hourlyProfile(4), 'Example cooling': hourlyProfile(4) })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue(hourlySeries(
    ['Example IT', 'Example cooling'], [2030, 2030, 2035, 2035, 2040],
    [[3, null], [2, null], [4, 1], [3, null], [5, 2]],
  ))
  open()
  const row = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2030, MW' })
  expect(row.value).toBe('3')
  const total = screen.getByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2030, MW' })
  expect(total.value).toBe('')
  expect(total.placeholder).toBe('Has hourly values')
  const chart = screen.getByRole('figure', { name: 'Load by planning year for electricity (MW)' })
  expect(within(chart).getAllByText('Has hourly values')).toHaveLength(2)
  expect(within(chart).getByText('7 MW (sum of highest loads)')).toBeTruthy()
})

it('uses a verified flat profile when the calculator expands it into planning periods', async () => {
  vi.mocked(networkApi.getInvestmentPeriods).mockResolvedValue({ periods: [], weightings: [] })
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ ...config, investment_periods: periods })
  vi.mocked(networkApi.getLoads).mockResolvedValue([{ ...load('Example IT', 0), p_set_peak: 80 }])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Example IT': hourlyProfile(2) })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue({
    index: ['2012-01-01T00:00:00', '2012-01-01T01:00:00'], columns: ['Example IT'], data: [[6], [8]],
  })
  open()
  const row = (await screen.findByRole('button', { name: 'Example IT' })).closest('tr')!
  expect(within(row).getByText('8 MW')).toBeTruthy()
  expect(within(row).getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2035, MW' }).value).toBe('10')
})

it('keeps hourly values unavailable when a staged network has no readable period labels', async () => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([{ ...load('Example IT', 0), p_set_peak: 37.5 }])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Example IT': hourlyProfile(1) })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue({
    index: ['2030-01-01T00:00:00'], columns: ['Example IT'], data: [[37.5]],
  })
  open()
  const row = (await screen.findByRole('button', { name: 'Example IT' })).closest('tr')!
  expect(within(row).getByText('Has hourly values')).toBeTruthy()
  expect(within(row).getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2030, MW' }).value).toBe('')
})

it('does not request peaks for the old load list while the project switches', async () => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 0)])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Example IT': hourlyProfile(3) })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue(hourlySeries(['Example IT'], periods, [[3], [4], [5]]))
  let finish!: (response: { periods: number[]; weightings: [] }) => void
  vi.mocked(networkApi.getInvestmentPeriods).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  open()
  await waitFor(() => expect(networkApi.getInvestmentPeriods).toHaveBeenCalledOnce())
  await act(async () => {
    useUIStore.setState({ projectSwitchInProgress: true })
    finish({ periods, weightings: [] })
  })
  expect(networkApi.getTimeseries).not.toHaveBeenCalled()
  expect(await screen.findByText(/the open project changed/i)).toBeTruthy()
  act(() => useUIStore.setState({ projectSwitchInProgress: false }))
  const peak = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2030, MW' })
  expect(peak.value).toBe('3')
})

it('loads the target project automatically after its delayed switch completes', async () => {
  open()
  expect(await screen.findByRole('button', { name: 'Example IT' })).toBeTruthy()

  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Target pumps', 0)])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Target pumps': hourlyProfile(3) })
  vi.mocked(networkApi.getTimeseries).mockResolvedValue(hourlySeries(['Target pumps'], periods, [[6], [7], [8]]))
  await act(async () => {
    useUIStore.setState({ projectSwitchInProgress: true, currentProject: 'Target site', lastProjectId: 'target-id' })
  })
  expect(await screen.findByRole('region', { name: /loading planning years and loads/i })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Example IT' })).toBeNull()
  expect(networkApi.getInvestmentPeriods).toHaveBeenCalledOnce()
  expect(networkApi.getTimeseries).not.toHaveBeenCalled()

  act(() => useUIStore.setState({ projectSwitchInProgress: false }))
  const peak = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Target pumps, 2030, MW' })
  expect(peak.value).toBe('6')
  expect(networkApi.getInvestmentPeriods).toHaveBeenCalledTimes(2)
  expect(networkApi.getTimeseries).toHaveBeenCalledExactlyOnceWith('loads', 'p_set', ['Target pumps'])
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
})

it.each([false, true])('discards a staged peak response after the active project ID changes (returns to original: %s)', async returns => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 0)])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({ 'Example IT': hourlyProfile(3) })
  let finish!: (response: Awaited<ReturnType<typeof networkApi.getTimeseries>>) => void
  vi.mocked(networkApi.getTimeseries).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  open()
  await waitFor(() => expect(networkApi.getTimeseries).toHaveBeenCalledOnce())
  await act(async () => {
    useUIStore.setState({ lastProjectId: 'other-example-id' })
    if (returns) useUIStore.setState({ lastProjectId: 'example-id' })
    finish(hourlySeries(['Example IT'], periods, [[30], [40], [50]]))
  })
  expect(await screen.findByText(/the open project changed/i)).toBeTruthy()
  expect(screen.queryByRole('textbox', { name: 'Example IT, 2030, MW' })).toBeNull()
})

it('keeps an hourly switched-off peak out of a constant-only editable total', async () => {
  const off = { ...load('Example cooling', 0), p_set_peak: 20, active: false }
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 3), off])
  vi.mocked(networkApi.getLoadProfiles).mockResolvedValue({
    'Example IT': { has_profile: false, section: 'electricity', bus: 'Example bus' }, 'Example cooling': hourlyProfile(4),
  })
  open()
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2030, MW' })
  expect(total.value).toBe('3')
  expect(total.readOnly).toBe(false)
  expect(screen.getByText('Switched off')).toBeTruthy()
  expect(screen.queryByText('Highest load')).toBeNull()
  expect(screen.queryByText(/highest loads may occur/i)).toBeNull()
})


it('keeps uncommitted year and load inputs when the same guided step remounts', async () => {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const page = (visible: boolean) => <QueryClientProvider client={query}>
    <StepDrafts><StepDraftScope id={2}>
      {visible && <GuidedYears onNext={vi.fn()} onOpenLoad={vi.fn()} />}
    </StepDraftScope></StepDrafts>
  </QueryClientProvider>
  const view = render(page(true))
  const total = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' })
  fireEvent.change(total, { target: { value: '14.25' } })
  fireEvent.change(screen.getByRole('textbox', { name: 'Add a year' }), { target: { value: '2045' } })
  view.rerender(page(false))
  view.rerender(page(true))
  expect((await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' })).value).toBe('14.25')
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Add a year' }).value).toBe('2045')
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

it.each([['1,200', null], ['1.250', 1.25], ['0,28', 0.28], ['', null], ['0', 0]])(
  'reads an entered number %j without confusing a missing value with zero', (input, result) => {
    expect(typedNumber(input)).toBe(result)
  },
)


function openDraftFrame() {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const page = (visible: boolean, actor: string) => <QueryClientProvider client={query}>
    <StepDrafts key={actor}><StepDraftScope id={2}>
      {visible && <GuidedYears onNext={vi.fn()} onOpenLoad={vi.fn()} />}
    </StepDraftScope></StepDrafts>
  </QueryClientProvider>
  const view = render(page(true, 'first actor'))
  return {
    reopen: (visible: boolean, actor = 'first actor') => view.rerender(page(visible, actor)),
    user: userEvent.setup(),
  }
}

async function startDeferredYearWrite(user: ReturnType<typeof userEvent.setup>) {
  const year = await screen.findByRole('textbox', { name: 'Add a year' })
  let finish!: (response: { periods: number[]; weightings: [] }) => void
  vi.mocked(networkApi.getInvestmentPeriods).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  fireEvent.change(year, { target: { value: '2045' } })
  await user.click(screen.getByRole('button', { name: 'Add year' }))
  await screen.findByRole('status')
  return () => act(async () => finish({ periods, weightings: [] }))
}

it('keeps the pending write locked when the same step is revisited', async () => {
  const { reopen, user } = openDraftFrame()
  const finish = await startDeferredYearWrite(user)
  reopen(false)
  reopen(true)
  const add = await screen.findByRole('button', { name: 'Add year' })
  expect(add.getAttribute('aria-disabled')).toBe('true')
  await user.click(add)
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
  await finish()
  await waitFor(() => expect(networkApi.setInvestmentPeriods).toHaveBeenCalledExactlyOnceWith({
    periods: [2030, 2035, 2040, 2045],
  }))
})

it('drops a pending preflight when the signed-in draft frame changes without a project change', async () => {
  const { reopen, user } = openDraftFrame()
  const finish = await startDeferredYearWrite(user)
  reopen(true, 'second actor')
  await finish()
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
  expect(screen.queryByText('The change could not be saved')).toBeNull()
})

it('warns before removing a stored operating period even without a load value', async () => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([])
  const { user } = open()
  await user.click(await screen.findByRole('button', { name: 'Remove 2035' }))
  expect(await screen.findByRole('dialog', { name: 'Remove a planning year?' })).toBeTruthy()
  expect(screen.getByText('Removing a year also removes its operating time range.')).toBeTruthy()
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
})

it('makes a locked singleton row and its total read-only', async () => {
  vi.mocked(networkApi.getLoads).mockResolvedValue([load('Example IT', 6)])
  const { user } = open()
  await user.click(await screen.findByRole('button', { name: 'Lock Example IT' }))
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Example IT, 2035, MW' }).readOnly).toBe(true)
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' }).readOnly).toBe(true)
  expect(simulationApi.updateSolverConfig).not.toHaveBeenCalled()
})

it('shows the project read failure and retries using the shared error state', async () => {
  vi.mocked(networkApi.getInvestmentPeriods).mockRejectedValueOnce(new Error('Example periods unavailable'))
  const { user } = open()
  expect(await screen.findByText('Example periods unavailable')).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Try again' }))
  expect((await screen.findByRole<HTMLInputElement>('textbox', { name: 'Total electricity, 2035, MW' })).value).toBe('12.5')
  expect(networkApi.setInvestmentPeriods).not.toHaveBeenCalled()
})
