// Phase 2 plan Task 6.3: the 3D legend — asset types always; the loading and
// SoC bands, with their thresholds as numbers, only while results show.
import { act, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import SiteLegend from './SiteLegend'
import { createResultsStore } from '../site3d/resultsStore'

const entries = [{ id: 'pv', label: 'PV field', color: '#16a34a', icon: 'sun' as const }, { id: 'bess', label: 'Battery storage', color: '#7c3aed', icon: 'battery' as const }]

describe('SiteLegend', () => {
  it('lists the types; the bands appear with their thresholds only while results show', () => {
    const store = createResultsStore()
    render(<SiteLegend entries={entries} results={store} />)
    expect(screen.getByText('PV field')).toBeTruthy()
    expect(screen.queryByText(/Loading/)).toBeNull()
    act(() => store.set({ idx: 0, iso: 't', states: new Map([['Generator:PV', { kind: 'output', mw: 1, cap: 2 }]]) }))
    expect(screen.queryByTestId('legend-loading')).toBeNull()        // no branch, no storage: no bands
    expect(screen.queryByTestId('legend-soc')).toBeNull()
    act(() => store.set({ idx: 0, iso: 't', states: new Map<string, never>([
      ['Line:L1', { kind: 'branch', p0: 1, cap: 2, unit: 'MVA', bus0: 'B', bus1: 'C' } as never],
      ['StorageUnit:S', { kind: 'storage', mw: 0, energy: 1, energyCap: 2 } as never],
    ]) }))
    const loading = screen.getByTestId('legend-loading').textContent!
    expect(loading).toMatch(/< ?50 %/); expect(loading).toMatch(/50.90 %/); expect(loading).toMatch(/≥ ?90 %/)
    const soc = screen.getByTestId('legend-soc').textContent!
    expect(soc).toMatch(/< ?20 %/); expect(soc).toMatch(/20.80 %/); expect(soc).toMatch(/≥ ?80 %/)
    act(() => store.set({ idx: 0, iso: '', states: new Map() }))
    expect(screen.queryByTestId('legend-loading')).toBeNull()
  })

  it('keys the glow of loads (cooling plant, data hall) in MW of peak only while a load shows', () => {
    const store = createResultsStore()
    render(<SiteLegend entries={entries} results={store} />)
    expect(screen.queryByTestId('legend-load')).toBeNull()
    act(() => store.set({ idx: 0, iso: 't', states: new Map<string, never>([['Load:cooling', { kind: 'load', mw: 3, peak: 6 } as never]]) }))
    expect(screen.getByTestId('legend-load').textContent).toMatch(/% of peak MW/)
  })

  it('names the data hall and cooling plant in the load key only when the site has them, and ignores a load without a peak', () => {
    const store = createResultsStore()
    const states = new Map<string, never>([['Load:L', { kind: 'load', mw: 3, peak: 6 } as never]])
    const { rerender } = render(<SiteLegend entries={entries} results={store} />)
    act(() => store.set({ idx: 0, iso: 't', states }))
    const plain = screen.getByTestId('legend-load').textContent!
    expect(plain).toMatch(/A load glows brighter/); expect(plain).not.toMatch(/Data hall|Cooling plant/)
    rerender(<SiteLegend entries={[...entries, { id: 'dataHall', label: 'Data hall', color: '#000', icon: 'load_elec' as const }, { id: 'dcCooling', label: 'Cooling plant', color: '#000', icon: 'power_to_heat' as const }]} results={store} />)
    const dc = screen.getByTestId('legend-load').textContent!
    expect(dc).not.toMatch(/A load glows/)
    expect(dc).toMatch(/Data hall glows/); expect(dc).toMatch(/Cooling plant gauge:/); expect(dc).toMatch(/≥ ?90 %/)
    act(() => store.set({ idx: 0, iso: 't', states: new Map<string, never>([['Load:L', { kind: 'load', mw: 3, peak: null } as never]]) }))
    expect(screen.queryByTestId('legend-load')).toBeNull()
  })
})
