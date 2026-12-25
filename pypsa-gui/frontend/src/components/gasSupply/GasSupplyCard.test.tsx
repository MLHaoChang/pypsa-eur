// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { gasSupplyApi, type GasSupply } from '../../api/gasSupply'
import { useUIStore } from '../../store/uiStore'
import * as parameter from '../../catalogue/openParameter'
import { GasSupplyCard, GasSupplyLine, WithGasSupplyLink, ownRecordProblem } from './GasSupplyCard'

const STATE: GasSupply = {
  machines: ['genset_1'], mixed: [], country: '', can_be_cut: '', outages_per_year: null, outage_hours: null,
  good: { failures_per_year: 0.04, repair_hours: 2.3, source: 'Good source' },
  bad: { failures_per_year: 0.59, repair_hours: 15.8, source: 'Bad source' },
  country_has_figure: false, countries_with_figures: ['DE'],
}
const show = (node: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>)

beforeEach(() => {
  vi.restoreAllMocks()
  useUIStore.setState({ currentProject: 'p', readOnly: false, uiMode: 'guided' })
  vi.spyOn(gasSupplyApi, 'save').mockResolvedValue(STATE)
})

describe('the gas supply card', () => {
  it('is absent on a site without a machine on piped gas', async () => {
    const get = vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, machines: [] })
    show(<><GasSupplyCard /><GasSupplyLine origin="Backup and power" /></>)
    await waitFor(() => expect(get).toHaveBeenCalled())
    expect(screen.queryByTestId('gas-supply-card')).toBeNull()
    expect(screen.queryByTestId('gas-supply-line')).toBeNull()
  })

  it('starts at “Not known” and saves an answer at once', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue(STATE)
    show(<GasSupplyCard />)
    expect((await screen.findByTestId<HTMLInputElement>('gas-supply-cut-unknown')).checked).toBe(true)
    await userEvent.click(screen.getByTestId('gas-supply-cut-yes'))
    expect(vi.mocked(gasSupplyApi.save).mock.calls[0][0]).toEqual({ can_be_cut: 'yes' })
  })

  it('lists the countries by name and saves the code', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue(STATE)
    show(<GasSupplyCard />)
    await userEvent.selectOptions(await screen.findByTestId('gas-supply-country'), 'Germany')
    expect(vi.mocked(gasSupplyApi.save).mock.calls[0][0]).toEqual({ country: 'DE' })
  })

  it('shows no value where the buses differ, and says so', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, country: null, can_be_cut: null, mixed: ['country', 'can_be_cut'] })
    show(<GasSupplyCard />)
    expect((await screen.findByTestId<HTMLSelectElement>('gas-supply-country')).value).toBe('')
    expect(screen.getByTestId('gas-supply-country-mixed').textContent).toContain('Different countries are set on the buses of this site.')
    for (const x of ['yes', 'no', 'unknown']) expect(screen.getByTestId<HTMLInputElement>(`gas-supply-cut-${x}`).checked).toBe(false)
  })

  it('says so on the line too, and offers a way out on the card', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, can_be_cut: null, mixed: ['can_be_cut'] })
    show(<><GasSupplyCard /><GasSupplyLine origin="Backup and power" /></>)
    expect((await screen.findByTestId('gas-supply-line')).textContent).toContain('different answers are set on the buses of this site')
    expect(screen.getByTestId('gas-supply-cut-mixed').textContent).toContain('Choose one here for the whole site.')
  })

  it('names the record that counts where the buses hold different ones, and can take them back', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, good: null, mixed: ['outages_per_year'], outage_hours: 5,
      bad: { failures_per_year: 2, repair_hours: 5, source: 'Your values' } })
    show(<GasSupplyCard />)
    expect((await screen.findByTestId('gas-supply-own-mixed')).textContent).toContain('The worst one counts: 10 h a year without gas.')
    expect(screen.getByTestId<HTMLDetailsElement>('gas-supply-details').open).toBe(true)
    expect(screen.getByTestId('gas-supply-country-help').textContent).toContain('Not used: your own figures count.')
    await userEvent.clear(screen.getByTestId('gas-supply-hours'))
    await userEvent.click(screen.getByTestId('gas-supply-own-save'))
    expect(vi.mocked(gasSupplyApi.save).mock.calls[0][0]).toEqual({ outages_per_year: null, outage_hours: null })
  })

  it('shows a stored record that leaves no hour with gas, and why it does not count', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, outages_per_year: 400, outage_hours: 24, problem: 'x' })
    show(<GasSupplyCard />)
    expect((await screen.findByTestId<HTMLInputElement>('gas-supply-rate')).value).toBe('400')
    expect(screen.getByTestId('gas-supply-own-problem').textContent).toContain('These leave no hour of the year with gas.')
    expect(screen.getByTestId<HTMLDetailsElement>('gas-supply-details').open).toBe(true)
  })

  it('names a country without a published figure', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, country: 'ES' })
    show(<GasSupplyCard />)
    expect((await screen.findByTestId('gas-supply-country-no-figure')).textContent)
      .toBe('No published figure for Spain: the worst published one counts.')
  })

  it('says that it could not be read, and tries again', async () => {
    const get = vi.spyOn(gasSupplyApi, 'get').mockRejectedValueOnce(new Error('500')).mockResolvedValue(STATE)
    show(<GasSupplyCard />)
    expect((await screen.findByTestId('gas-supply-card-failed')).textContent).toContain('The gas supply could not be read.')
    await userEvent.click(screen.getByText('Try again'))
    expect(await screen.findByTestId('gas-supply-card')).toBeTruthy()
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('takes both own figures or neither', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue(STATE)
    show(<GasSupplyCard detailsOpen />)
    await userEvent.type(await screen.findByTestId('gas-supply-rate'), '0.5')
    expect(screen.getByTestId('gas-supply-own-problem').textContent).toContain('Enter both, or leave both empty.')
    expect(screen.getByTestId<HTMLButtonElement>('gas-supply-own-save').disabled).toBe(true)
    await userEvent.type(screen.getByTestId('gas-supply-hours'), '12')
    await userEvent.click(screen.getByTestId('gas-supply-own-save'))
    expect(vi.mocked(gasSupplyApi.save).mock.calls[0][0]).toEqual({ outages_per_year: 0.5, outage_hours: 12 })
  })

  it('says that the country does not count beside own figures', async () => {
    vi.spyOn(gasSupplyApi, 'get').mockResolvedValue({ ...STATE, outages_per_year: 1, outage_hours: 2, good: null })
    show(<GasSupplyCard />)
    expect((await screen.findByTestId('gas-supply-country-help')).textContent).toContain('Not used: your own figures count.')
    expect(screen.queryByTestId('gas-supply-good')).toBeNull()
  })

  it('refuses figures that make no record', () => {
    expect(ownRecordProblem('', '')).toBeNull()
    expect(ownRecordProblem('0', '5')).toBeNull()
    for (const [r, h] of [['1', ''], ['-1', '5'], ['1', '0'], ['9000', '1']]) expect(ownRecordProblem(r, h)).not.toBeNull()
  })
})

describe('sentences that send the user to the card', () => {
  it('carry the link in place of the words', async () => {
    show(<WithGasSupplyLink text="In a year without any gas 212 h. State it under Gas supply." />)
    expect(document.body.textContent).toContain('In a year without any gas 212 h. State it under Gas supply ›')
    await userEvent.click(screen.getByTestId('open-gas-supply'))
    expect(useUIStore.getState().fieldDrawer?.field).toBe('gas_supply')
  })

  it('lead to the question at the first of two cables that may fail together', async () => {
    const open = vi.spyOn(parameter, 'openParameter').mockReturnValue(true)
    show(<WithGasSupplyLink text={'Not decided: the goal is reached only if “A 1” and “B” don\'t fail together, and that is not '
      + 'stated. Without electricity 0.9 h a year if they never do, 88 h if they always do. Say whether they share a trench or a board.'} />)
    expect(document.body.textContent).toContain('if they always do. Say whether they share a trench or a board ›')
    await userEvent.click(screen.getByTestId('open-feeder-question'))
    expect(open).toHaveBeenCalledWith({ entry: { scope: 'Link', model_name: 'shares_feeder_route' }, asset: 'A 1' })
  })

  it('stay as they are otherwise', () => {
    show(<WithGasSupplyLink text="Reached even in the bad case." />)
    expect(screen.queryByTestId('open-gas-supply')).toBeNull()
  })
})
