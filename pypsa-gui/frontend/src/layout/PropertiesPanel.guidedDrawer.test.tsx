// Guided drawer card-only (exp-cat 03b follow-up 2); originally obstacle 3 (guided-mode spec §2.7): the EH tagging tour's targets
// (`eh-bus-fields`, `eh-link-role`) render only in the Bus / Link card's Edit
// form. `uiStore.propertiesEditRequest` lets the tour's `prepare` (and the
// tour's `reveal` ids) put the card into Edit; the card consumes the request
// and clears it. P30 (B10): the request names the component
// (`{type, name}`); only the card showing that component takes it, and a
// selection change clears it.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import type { Bus, Link } from '../api/types'
import PropertiesPanel from './PropertiesPanel'

vi.mock('../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/network')>()
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getBuses: vi.fn(), getCarriers: vi.fn(), getGenerators: vi.fn(),
      getLoads: vi.fn(), getStorageUnits: vi.fn(), getStores: vi.fn(),
      getLinks: vi.fn(), getLinkProfiles: vi.fn(),
    },
  }
})

const BUS = { name: 'hub', v_nom: 1, carrier: 'AC', x: 0, y: 0, country: '',
  unit: '', control: 'PQ', sub_network: '' } as Bus
const LINK = {
  name: 'imp', bus0: 'grid', bus1: 'hub', carrier: 'AC', p_nom: 100,
  p_nom_extendable: false, p_nom_min: 0, p_nom_max: null, p_min_pu: 0,
  p_max_pu: 1, efficiency: 1, marginal_cost: 0, capital_cost: 0,
  build_year: 2025, lifetime: null,
} as Link

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><PropertiesPanel /></QueryClientProvider>)
}

beforeEach(() => {
  for (const fn of ['getCarriers', 'getGenerators', 'getLoads', 'getStorageUnits', 'getStores'] as const) {
    vi.mocked(networkApi[fn]).mockReset().mockResolvedValue([])
  }
  vi.mocked(networkApi.getBuses).mockReset().mockResolvedValue([BUS])
  vi.mocked(networkApi.getLinks).mockReset().mockResolvedValue([LINK])
  vi.mocked(networkApi.getLinkProfiles).mockReset().mockResolvedValue({})
})

afterEach(() => {
  useUIStore.setState({ currentProject: null, selectedComponent: null, propertiesEditRequest: null, fieldDrawer: null, uiMode: 'expert' })
})

describe('PropertiesPanel header', () => {
  it('shows its own header and View results in Expert, but not inside a Guided drawer', async () => {
    useUIStore.setState({ currentProject: 'Demo', uiMode: 'expert', selectedComponent: { type: 'Bus', name: 'hub' } })
    const { unmount } = renderPanel()
    expect(await screen.findByText('View results')).toBeTruthy()
    unmount()
    useUIStore.setState({ uiMode: 'guided',
      fieldDrawer: { section: 'assets', panel: null, component: 'Bus', entity: 'hub', field: 'v_nom' } })
    renderPanel()
    await waitFor(() => expect(networkApi.getBuses).toHaveBeenCalled())
    expect(screen.queryByText('View results')).toBeNull()
    expect(screen.queryByTitle('Deselect')).toBeNull()
  })
})
