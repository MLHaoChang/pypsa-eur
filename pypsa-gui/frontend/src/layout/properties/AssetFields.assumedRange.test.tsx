// ASSUMED-RANGE-1: what the reliability studies assume for an asset without a forced-outage rate, in words under the choice.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import fixture from '../../test/fixtures/assetSchema.json'
import type { AssetSchema } from '../../api/assetSchema'
import { assumedRangesApi } from '../../api/assumedRanges'
import { AssetFieldsEdit, assetReadoutItems } from './AssetFields'
import type { Bus } from '../../api/types'
import type { FS } from './cardKit'

const SCHEMA = (fixture as Record<string, unknown>).Link as AssetSchema
const BASE: FS = { name: 'mill', bus0: 'mv', bus1: 'ore', p_nom: '5' }
const OWN: FS = {
  outage_range: 'own', failures_per_year_good: '1', repair_hours_good: '10', failures_per_year_bad: '4', repair_hours_bad: '100',
}

const bus = (name: string, v_nom: number) => ({ name, v_nom }) as Bus

function card(fs: FS, buses: Bus[] = [], feeders_with: string[] = []) {
  const all = { ...BASE, ...fs }
  render(<QueryClientProvider client={new QueryClient()}><div>
    <AssetFieldsEdit schema={{ ...SCHEMA, feeders_with }} fs={all} set={() => {}} current={all} carriers={[]} buses={buses} />
  </div></QueryClientProvider>)
}

beforeEach(() => {
  vi.spyOn(assumedRangesApi, 'classes').mockResolvedValue([
    { key: 'grinding_mill', label: 'Grinding mill', good: { failures_per_year: 14, repair_hours: 2.4, source: 'Table 7' },
      bad: { failures_per_year: 28.5, repair_hours: 22.6, source: 'Table 8' } },
    { key: 'battery', label: 'Battery', good: { failures_per_year: 2, repair_hours: 5, source: 'Report' }, bad: null, note: 'Typical ones are better.' },
    { key: 'grid_connection_with_spare_transformer', label: 'Grid connection with spare transformer', good: null, bad: null,
      note: 'Enter the hours.', asks_replacement_hours: true },
  ])
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('the choice "Without failure data, assume"', () => {
  it('says what happens when nothing is chosen', () => {
    card({})
    expect(screen.getByRole('option', { name: 'Nothing' })).toBeTruthy()
    expect(screen.getByTestId('assumed-range-none').textContent)
      .toBe('Counted as never failing, unless the library has a value for its carrier.')
    expect(screen.queryByText('Good case: failures a year (per year)')).toBeNull()
  })

  it('shows both cases of a machine class with where they come from', async () => {
    card({ outage_range: 'grinding_mill' })
    expect((await screen.findByTestId('assumed-range-good')).textContent)
      .toBe('Good case: 14 failures a year, 2.4 h to repair each AssumedTable 7')
    expect(screen.getByTestId('assumed-range-bad').textContent)
      .toBe('Bad case: 28.5 failures a year, 22.6 h to repair each AssumedTable 8')
  })

  it('says when a class has no bad case', async () => {
    card({ outage_range: 'battery' })
    expect((await screen.findByTestId('assumed-range-bad')).textContent).toMatch(/^No bad case: .*stays undecided\.$/)
  })

  it('asks for the hours until the transformer is replaced, and shows no case of its own', async () => {
    card({ outage_range: 'grid_connection_with_spare_transformer' })
    expect((await screen.findByTestId('assumed-range-hours-missing')).textContent).toMatch(/^Enter the hours until/)
    expect(screen.getByText(/^Hours until the transformer is replaced/)).toBeTruthy()
    expect(screen.queryByTestId('assumed-range-good')).toBeNull()
    expect(screen.queryByTestId('assumed-range-bad')).toBeNull()
  })

  it('shows both cases for the hours entered, with where they come from', async () => {
    vi.mocked(assumedRangesApi.classes).mockImplementation(async hours => [
      { key: 'grid_connection_with_spare_transformer', label: 'Grid connection with spare transformer', note: null, asks_replacement_hours: true,
        good: hours ? { failures_per_year: 0.04, repair_hours: hours, source: 'Survey A' } : null,
        bad: hours ? { failures_per_year: 0.07, repair_hours: hours + 1, source: 'Survey B' } : null }])
    card({ outage_range: 'grid_connection_with_spare_transformer', replacement_hours: '48' })
    expect((await screen.findByTestId('assumed-range-good')).textContent)
      .toBe('Good case: 0.04 failures a year, 48 h to repair each AssumedSurvey A')
    expect(screen.getByTestId('assumed-range-bad').textContent)
      .toBe('Bad case: 0.07 failures a year, 49 h to repair each AssumedSurvey B')
    expect(screen.queryByTestId('assumed-range-hours-missing')).toBeNull()
  })

  describe('a buried cable', () => {
    beforeEach(() => {
      vi.mocked(assumedRangesApi.classes).mockImplementation(async (_hours, km) => [
        { key: 'buried_cable', label: 'Buried cable, 11 to 33 kV', note: 'The breakers are not counted.', asks_cable_length: true,
          good: { failures_per_year: 0.02085 * (km ?? 1), repair_hours: 93.45, source: 'Survey A' },
          bad: { failures_per_year: km ? 0.032 * km : 0.261, repair_hours: km ? 184 : 168, source: 'Survey B' } }])
    })

    it('asks for the length, and says what stands in for it until then', async () => {
      card({ outage_range: 'buried_cable' })
      expect((await screen.findByTestId('assumed-range-length-missing')).textContent)
        .toBe('Not stated: the good case assumes 1 km, the bad case 44 hours out of service a year.')
      expect((await screen.findByTestId('assumed-range-bad')).textContent).toContain('0.261 failures a year, 168 h to repair each')
    })

    it('follows the length', async () => {
      card({ outage_range: 'buried_cable', cable_length_km: '3' })
      expect((await screen.findByTestId('assumed-range-good')).textContent).toContain('0.0626 failures a year, 93.5 h to repair each') // three digits, as in "To check"
      expect(screen.queryByTestId('assumed-range-length-missing')).toBeNull()
      expect(screen.getByText(/^Cable length/)).toBeTruthy()
    })

    it('refuses a length below 0', async () => {
      card({ outage_range: 'buried_cable', cable_length_km: '-2' })
      expect((await screen.findByTestId('assumed-range-length-wrong')).textContent).toBe('The length of the cable has to be above 0 km.')
      expect(screen.queryByTestId('assumed-range-good')).toBeNull()
    })

    it('asks about a shared trench beside the other cable, one answer for both', async () => {
      card({ outage_range: 'buried_cable', cable_length_km: '1' }, [], ['feeder B'])
      expect(await screen.findByTestId('assumed-range-pair')).toBeTruthy()
      expect(screen.getByTestId('feeder-pair-question').textContent)
        .toBe('Do this cable and “feeder B” share a trench or a board? The answer counts for both.')
      expect(screen.getByRole('option', { name: 'Not known' })).toBeTruthy()
    })

    it('says nothing of a second cable where there is none', async () => {
      card({ outage_range: 'buried_cable', cable_length_km: '1' })
      await screen.findByTestId('assumed-range-good')
      expect(screen.queryByTestId('assumed-range-pair')).toBeNull()
      expect(screen.queryByTestId('feeder-pair-question')).toBeNull()
    })

    it.each<[number, number, boolean]>([[11, 11, false], [10, 10, false], [110, 110, true], [1, 11, false], [6, 6, true]])(
      'at %i and %i kV: the note on the voltage shows %s', async (from, to, shows) => {
        card({ outage_range: 'buried_cable', cable_length_km: '1' }, [bus('mv', from), bus('ore', to)])
        await screen.findByTestId('assumed-range-good')
        expect(screen.queryByTestId('assumed-range-voltage') !== null).toBe(shows)
      })
  })

  it('is not used while a rate is set, and keeps the choice', () => {
    card({ outage_range: 'grinding_mill', outage_rate_value: '5' })
    expect(screen.getByTestId('assumed-range-unused')).toBeTruthy()
    expect(screen.queryByTestId('assumed-range-good')).toBeNull()
  })

  it('takes the user\'s own two cases', () => {
    card(OWN)
    expect(screen.getByTestId('assumed-range-own').textContent).toBe('AssumedYour values')
  })

  it.each<[Partial<FS>, string]>([
    [{ failures_per_year_bad: '0.05' }, 'The bad case has to be at least as bad as the good case: at least as many hours out a year (failures × hours), and repairs at least as long.'],
    [{ repair_hours_bad: '5' }, 'The bad case has to be at least as bad as the good case: at least as many hours out a year (failures × hours), and repairs at least as long.'],
    [{ repair_hours_good: '' }, 'Enter failures a year and hours to repair for the good case.'],
    [{ repair_hours_bad: '' }, 'The bad case needs both failures a year and hours to repair.'],
    [{ failures_per_year_bad: '10', repair_hours_bad: '900' }, '10 failures a year of 900 h each leave no hour of the year running.'],
  ])('names what is wrong with %j', (change, text) => {
    card({ ...OWN, ...change } as FS)
    expect(screen.getByTestId('assumed-range-problem').textContent).toBe(text)
  })

  it('takes fewer failures with much longer repairs as the worse case', () => {
    card({ ...OWN, failures_per_year_good: '3.17', repair_hours_good: '67', failures_per_year_bad: '2.82', repair_hours_bad: '1687' })
    expect(screen.getByTestId('assumed-range-own')).toBeTruthy()
  })

  it('reads by its name on the closed card', () => {
    const shown = (choice: string) => assetReadoutItems(SCHEMA, { ...BASE, outage_range: choice }).find(i => i.field === 'outage_range')?.value
    expect(shown('grinding_mill')).toBe('Grinding mill')
    expect(shown('own')).toBe('My own good and bad case')
    expect(shown('')).toBeUndefined()
  })
})
