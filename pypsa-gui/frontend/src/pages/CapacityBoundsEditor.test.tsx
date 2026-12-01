// The capacity-bounds editor's empty state (expert-catalogue 02c, RAW-NAMES-1):
// it names the Extendable setting with the Properties panel's own word, taken
// from that panel's word map, and shows no model name.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/network')>()
  const empty = vi.fn(async () => [])
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getGenerators: empty, getStorageUnits: empty, getStores: empty,
      getLinks: empty, getLines: empty, getTransformers: empty,
      listVintageBounds: vi.fn(async () => ({ bounds: {} })),
      getInvestmentPeriods: vi.fn(async () => ({ periods: [] })),
    },
  }
})

import CapacityBoundsEditor, { EXTENDABLE_LABEL } from './CapacityBoundsEditor'
import { FIELD_MAP } from '../layout/CreationForm'
import { ownerWord } from '../catalogue/fieldWords'

afterEach(cleanup)

describe('CapacityBoundsEditor empty state', () => {
  it('uses the Properties panel word for Extendable, from its word map', () => {
    const ext = Object.values(FIELD_MAP).flat().filter(f => /^(p|e)_nom_extendable$/.test(f.key))
    expect(ext.length).toBeGreaterThan(5)
    for (const f of ext) expect(f.label, f.key).toBe(EXTENDABLE_LABEL)
    // The edit form takes its label from the Parameter catalogue: the same word.
    for (const [key, owner] of [['p_nom_extendable', 'Generator'], ['p_nom_extendable', 'Link'],
      ['p_nom_extendable', 'StorageUnit'], ['e_nom_extendable', 'Store'], ['s_nom_extendable', 'Line']]) {
      expect(ownerWord(key, owner), `${owner}.${key}`).toBe(EXTENDABLE_LABEL)
    }
  })

  it('says the cause first, in plain words, with no model name and no link', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><CapacityBoundsEditor /></QueryClientProvider>)
    const empty = await screen.findByTestId('capacity-bounds-empty')
    expect(empty.textContent!.replace(/\s+/g, ' ').trim()).toBe(
      `No asset in this network is sized by the optimiser. Tick “${EXTENDABLE_LABEL}” on an asset to list it here.`)
    expect(empty.textContent).not.toMatch(/_nom|=True|›/)
    expect(empty.querySelector('a, button, code')).toBeNull()
  })
})

describe('read-only during a run (template-e2e 25)', () => {
  it('disables the editor while the workbench is read-only', async () => {
    const { useUIStore } = await import('../store/uiStore')
    const { networkApi } = await import('../api/network')
    vi.mocked(networkApi.getGenerators).mockResolvedValue(
      [{ name: 'g1', carrier: 'gas', p_nom_extendable: true, p_nom: 1 }] as never)
    useUIStore.getState().setSolvingReadOnly(true)
    try {
      render(<QueryClientProvider client={new QueryClient()}><CapacityBoundsEditor /></QueryClientProvider>)
      const fs = await screen.findByTestId('bounds-fieldset') as HTMLFieldSetElement
      expect(fs.disabled).toBe(true)
    } finally {
      useUIStore.getState().setSolvingReadOnly(false)
    }
  })
})
