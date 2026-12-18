// GK B T3 at the card (expert-catalogue issue 03): `options_plain` is display only.
// A card edit, save and reload through the Properties panel (what the Guided field
// drawer and Expert both render), in each mode, keeps the raw stored option, and
// an unknown stored option reads as itself, flagged, and survives a save of
// another field (never blank or coerced). The catalogue entry is the real one.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import parity from '../test/fixtures/templateParity.generated.json'
import { useUIStore } from '../store/uiStore'
import { seedRows } from '../test/seedRows'
import { CATALOGUE_KEY } from '../catalogue/useCatalogue'
import { usePanelView } from '../catalogue/panelStore'

vi.mock('../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/network')>()
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getBuses: vi.fn(async () => []),
      getCarriers: vi.fn(async () => []),
      getLinkProfiles: vi.fn(async () => ({})),
      updateLink: vi.fn(async () => ({ name: 'crusher' })),
      deleteLink: vi.fn(),
      getCatalog: vi.fn(async (component: string) => ({ component, attributes: [] })),
      listTimeseries: vi.fn(async () => []),
    },
  }
})
vi.mock('../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/simulation')>()
  return {
    ...actual,
    simulationApi: { ...actual.simulationApi, getSolverConfig: vi.fn(async () => ({ mode: 'lopf' })) },
  }
})

import { networkApi } from '../api/network'
import PropertiesPanel from './PropertiesPanel'

const LINK = {
  name: 'crusher', bus0: 'mv', bus1: 'ore', carrier: 'electricity', p_nom: 12, p_nom_extendable: false,
  efficiency: 1, marginal_cost: 0, capital_cost: 0, eh_process: true, motor_kw: 900, start_method: 'dol',
} as const

async function editCard(stored: string) {
  const link = { ...LINK, start_method: stored } as never
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  seedRows(client, 'Demo', 'links', [link])
  client.setQueryData(CATALOGUE_KEY, parity.catalogue)
  client.setQueryData(['assetSchema', 'Link'], parity.schemas.Link)
  useUIStore.setState({ selectedComponent: { type: 'Link', name: 'crusher' }, rightPanelOpen: true })
  render(<QueryClientProvider client={client}><PropertiesPanel showFootprintEditor={false} /></QueryClientProvider>)
  await userEvent.click(await screen.findByRole('button', { name: /^edit/i }))
  // The start method sits behind its group's Advanced fold in both modes (Essentials in Guided, Basic in Expert).
  fireEvent.click(await screen.findByTestId('panel-group-electrical-advanced'))
  return within(screen.getByTestId('asset-enum-start_method')).getByRole('combobox') as HTMLSelectElement
}

async function save(): Promise<Record<string, unknown>> {
  await userEvent.click(screen.getByRole('button', { name: /^save$/i }))
  await waitFor(() => expect(networkApi.updateLink).toHaveBeenCalled())
  return vi.mocked(networkApi.updateLink).mock.calls.at(-1)![1] as Record<string, unknown>
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  usePanelView.setState({ depth: 'basic', lens: 'all', reveal: null })
  vi.mocked(networkApi.updateLink).mockClear()
})
afterEach(() => {
  cleanup()
  useUIStore.setState({ currentProject: null, uiMode: 'expert', selectedComponent: null })
})

describe.each(['guided', 'expert'] as const)('stored option round trip through the %s card (GK B T3)', mode => {
  beforeEach(() => useUIStore.setState({ uiMode: mode }))

  it('picks by plain name, saves the raw option, and reads it back by plain name after a reload', async () => {
    const select = await editCard('dol')
    expect(within(select).getByText('Soft starter')).toBeTruthy()
    fireEvent.change(select, { target: { value: 'soft' } })
    expect((await save()).start_method).toBe('soft')

    cleanup()
    // Reload: the card reads the stored value back.
    const again = await editCard('soft')
    expect(again.value).toBe('soft')
    expect(again.selectedOptions[0].textContent).toBe('Soft starter')
    expect((await save()).start_method).toBe('soft')
  })

  it('an unknown stored option reads as itself, flagged, and a save of another field keeps it', async () => {
    const select = await editCard('star_delta_x')
    expect(select.value).toBe('star_delta_x')
    // Displayed as itself: never blank, never the first option.
    expect(select.selectedOptions[0].textContent).toContain('star_delta_x')
    expect(screen.getByTestId('asset-enum-unknown-start_method').textContent).toContain('star_delta_x')
    fireEvent.change(within(screen.getByTestId('param-link.motor_rating')).getByRole('spinbutton'), { target: { value: '950' } })
    const sent = await save()
    expect(Object.prototype.hasOwnProperty.call(sent, 'start_method')).toBe(true)
    expect(sent.start_method).toBe('star_delta_x')
    expect(sent.motor_kw).toBe(950)
  })
})
