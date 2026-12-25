import { describe, it, expect, vi } from 'vitest'
import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { useAssetSchema } from './useAssetSchema'
import { assetSchemaApi } from '../api/assetSchema'

vi.unmock('./useAssetSchema')
vi.mock('../api/network', () => ({ networkApi: { undoInfo: vi.fn() } }))
vi.mock('../api/assetSchema', () => ({ assetSchemaApi: { get: vi.fn(), units: vi.fn() } }))
import { useUIStore } from '../store/uiStore'
import { networkApi } from '../api/network'
import { buildPatch, seedForm } from '../utils/assetForm'

const field = (key: string, unit_display: string, scale: number) =>
  ({ key, unit_display, unit_storage: unit_display, scale, kind: 'number', derived: false }) as never

function wrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>
}

describe('useAssetSchema cost units on a tonne bus (ui-modern 05d)', () => {
  it('shows per-tonne units with scale 1 for a cost field, and leaves an energy bus alone', async () => {
    useUIStore.setState({ currentProject: 'Demo' })
    vi.mocked(assetSchemaApi.get).mockResolvedValue({
      component: 'Generator',
      groups: [{ id: 'investment', label: 'x', fields: [field('overnight_cost', 'EUR/kW', 0.001), field('marginal_cost', 'EUR/MWh', 1)] }],
    } as never)
    const units = vi.mocked(assetSchemaApi.units)
    units.mockResolvedValue({ component: 'Generator', name: 'g', units: {},
      costs: { overnight_cost: { unit: 'EUR/(t/h)', scale: 1 }, marginal_cost: { unit: 'EUR/t', scale: 1 } } })
    const t = renderHook(() => useAssetSchema('Generator', 'g'), { wrapper: wrapper() })
    await waitFor(() => expect(t.result.current.data?.groups[0].fields[0].unit_display).toBe('EUR/(t/h)'))
    const [oc, mc] = t.result.current.data!.groups[0].fields
    expect([oc.scale, oc.unit_storage, mc.unit_display]).toEqual([1, 'EUR/(t/h)', 'EUR/t'])
    // write path: 123.4 EUR/t is stored as exactly 123.4; stored 0.1234 reads back as 0.1234
    expect(buildPatch([oc], { overnight_cost: '123.4' }, { overnight_cost: 0 })).toEqual({ overnight_cost: 123.4 })
    expect(seedForm([oc], { overnight_cost: 0.1234 })).toEqual({ overnight_cost: '0.1234' })
    expect(oc.unit_note).toMatch(/stored as entered/)

    units.mockResolvedValue({ component: 'Generator', name: 'e', units: {}, costs: {} })
    const e = renderHook(() => useAssetSchema('Generator', 'e'), { wrapper: wrapper() })
    await waitFor(() => expect(units).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(e.result.current.data).toBeTruthy())
    expect(e.result.current.data?.groups[0].fields[0]).toMatchObject({ unit_display: 'EUR/kW', scale: 0.001 })
    expect(e.result.current.data?.groups[0].fields[0].unit_note).toBeUndefined()
    // an energy asset still stores x1000 from EUR/kW
    expect(buildPatch([e.result.current.data!.groups[0].fields[0]], { overnight_cost: '123.4' }, { overnight_cost: 0 })).toEqual({ overnight_cost: 123400 })
  })

  it('asks about a shared trench only where the loads have another cable', async () => {
    useUIStore.setState({ currentProject: 'Demo' })
    vi.mocked(assetSchemaApi.get).mockResolvedValue({
      component: 'Link', groups: [{ id: 'performance', label: 'x', fields: [field('p_nom', 'MW', 1), field('shares_feeder_route', '', 1)] }],
    } as never)
    const read = async (name: string, feeders_with: string[]) => {
      vi.mocked(assetSchemaApi.units).mockResolvedValue({ component: 'Link', name, units: {}, costs: {}, feeders_with })
      const t = renderHook(() => useAssetSchema('Link', name), { wrapper: wrapper() })
      await waitFor(() => expect(t.result.current.data).toBeTruthy())
      return t.result.current.data!
    }
    const two = await read('a', ['b'])
    expect([two.feeders_with, two.groups[0].fields.length]).toEqual([['b'], 2])
    const one = await read('c', [])
    expect([one.feeders_with, one.groups[0].fields.map(f => f.key)]).toEqual([undefined, ['p_nom']])
  })

  const schema = { component: 'Generator', groups: [{ id: 'investment', label: 'x', fields: [field('overnight_cost', 'EUR/kW', 0.001)] }] } as never

  it('gives no schema, so no cost can be written under the class scale, while the units load or have failed', async () => {
    useUIStore.setState({ currentProject: 'Demo' })
    vi.mocked(assetSchemaApi.get).mockResolvedValue(schema)
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false, network_revision: 1 })
    vi.mocked(assetSchemaApi.units).mockRejectedValue(new Error('500'))
    const t = renderHook(() => useAssetSchema('Generator', 'g'), { wrapper: wrapper() })
    await waitFor(() => expect(assetSchemaApi.units).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 50))
    expect(t.result.current.data).toBeUndefined()
    expect(t.result.current.unitsReady).toBe(false)
  })

  it('re-reads the units when the network revision moves (undo, a BottomPanel edit, a restore)', async () => {
    useUIStore.setState({ currentProject: 'Demo' })
    vi.mocked(assetSchemaApi.get).mockResolvedValue(schema)
    vi.mocked(assetSchemaApi.units).mockReset().mockResolvedValue({ component: 'Generator', name: 'g', units: {}, costs: {} })
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false, network_revision: 1 })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const w = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    const t = renderHook(() => useAssetSchema('Generator', 'g'), { wrapper: w })
    await waitFor(() => expect(t.result.current.unitsReady).toBe(true))
    const before = vi.mocked(assetSchemaApi.units).mock.calls.length
    vi.mocked(assetSchemaApi.units).mockResolvedValue({ component: 'Generator', name: 'g', units: {},
      costs: { overnight_cost: { unit: 'EUR/(t/h)', scale: 1 } } })
    qc.setQueryData(['undoInfo', 'Demo'], { depth: 1, unsaved: true, network_revision: 2 })
    await waitFor(() => expect(t.result.current.data?.groups[0].fields[0].unit_display).toBe('EUR/(t/h)'))
    expect(vi.mocked(assetSchemaApi.units).mock.calls.length).toBeGreaterThan(before)
  })
})
