// exp-cat 04c: the Assumed dot follows every stamp change. useCanvasMarks keys
// `GET /network/assumed_fields` on the edit counter (`network_revision`), which
// every accepted write moves (a panel save, a chat edit, undo, a revert), so a
// moved counter re-reads the list wherever the write came from (GK B 78, 5).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import { entry } from '../catalogue/testEntries'
import { nk } from '../utils/queryKeys'
import { useCanvasMarks, groupMark, type MarkedAsset } from './CanvasStates'

let catalogue: Record<string, unknown> = {}
const FULL = {
  entries: [entry({ id: 'Generator.marginal_cost', model_name: 'marginal_cost', plain_name: 'Marginal cost', scope: 'Generator' })],
  functions: [], asset_types: [],
}
vi.mock('../catalogue/useCatalogue', () => ({ useCatalogue: () => catalogue }))
beforeEach(() => { catalogue = FULL })

const ASSETS: MarkedAsset[] = [
  { cls: 'Generator', name: 'g1', typeId: 'genset', row: { bus: 'b', marginal_cost: 10 } },
  { cls: 'Generator', name: 'g2', typeId: 'genset', row: { bus: 'b', marginal_cost: 10 } },
]

afterEach(() => vi.restoreAllMocks())

describe('useCanvasMarks: the Assumed dot', () => {
  it('marks the listed assets by plain name, keys the legend row, and re-reads when the edit counter moves', async () => {
    useUIStore.setState({ currentProject: 'Demo' })
    let revision = 1
    vi.spyOn(networkApi, 'undoInfo').mockImplementation(async () => ({ depth: 0, unsaved: false, network_revision: revision }))
    const assumed = vi.spyOn(networkApi, 'assumedFields')
      .mockResolvedValueOnce({ assets: { Generator: { g1: ['marginal_cost'] } } })
      .mockResolvedValue({ assets: {} })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    const { result } = renderHook(() => useCanvasMarks(ASSETS), { wrapper })

    await waitFor(() => expect(result.current.byAsset.get('Generator:g1')?.assumed?.words).toBe('Assumed: Marginal cost'))
    expect(result.current.byAsset.has('Generator:g2')).toBe(false)
    expect(result.current.shown.assumed).toBe(true)
    expect(groupMark(result.current, [{ cls: 'Generator', name: 'g1' }, { cls: 'Generator', name: 'g2' }])?.assumed?.names)
      .toEqual(['Marginal cost'])

    // A chat edit or an undo elsewhere: only the counter moves; the dot clears on the next read.
    revision = 2
    await act(async () => { await qc.invalidateQueries({ queryKey: nk('Demo', 'undoInfo') }) })
    await waitFor(() => expect(result.current.byAsset.get('Generator:g1')).toBeUndefined())
    expect(assumed).toHaveBeenCalledTimes(2)
    expect(result.current.shown.assumed).toBe(false)
  })
})

describe('useCanvasMarks: a partial catalogue', () => {
  it('marks nothing and does not throw when the payload has no entries or functions (a mocked {} answer)', () => {
    catalogue = {}
    useUIStore.setState({ currentProject: null })
    const qc = new QueryClient()
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    const { result } = renderHook(() => useCanvasMarks(ASSETS), { wrapper })
    expect(result.current.byAsset.size).toBe(0)
    expect(result.current.shown).toEqual({})
  })
})
