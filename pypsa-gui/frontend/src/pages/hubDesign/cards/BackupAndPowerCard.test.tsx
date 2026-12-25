// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// DC COH 16: one "Backup and power" card; the four requirements use one word set.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { campusApi, type IslandConfig } from '../../../api/campusElectrical'
import { resultsApi } from '../../../api/simulation'
import { useUIStore } from '../../../store/uiStore'
import { ISLAND_REQUIREMENT_LABELS } from '../../islandWords'
import { BackupAndPowerCard } from './BackupAndPowerCard'

vi.mock('../../../api/campusElectrical', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, island: vi.fn(), getDcLoad: vi.fn() } }
})
vi.mock('../../../hooks/useReliabilityGoal', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../hooks/useReliabilityGoal')>()
  return { ...actual, useReliabilityGoal: () => ({ goal: null, save: { mutate: vi.fn() } }) }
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

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(campusApi.island).mockResolvedValue(
    { config: CONFIG, revision: 'r1', study: null, presets: [], services: [], warnings: [] } as never)
  // An island or a plant has no data-centre load: the route refuses.
  vi.mocked(campusApi.getDcLoad).mockRejectedValue({ response: { status: 422, data: { detail: { error_kind: 'dc_load_invalid' } } } })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('BackupAndPowerCard', () => {
  it('shows the goal read-only with its link and each requirement with its source, in the one word set', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><BackupAndPowerCard /></QueryClientProvider>)
    expect(await screen.findByTestId('backup-and-power')).toBeTruthy()
    expect(screen.getByTestId('backup-goal-open').textContent).toBe('Set in Goal ›')
    for (const [f, label] of Object.entries(ISLAND_REQUIREMENT_LABELS)) {
      expect(screen.getByTestId(`island-backup-source-${f}`).textContent).toContain(label)
    }
    expect(screen.getByTestId('island-backup-source-sustained_h').textContent).toContain('Assumed')
    expect(screen.getAllByText(/Backup and power/)).toHaveLength(1)
    await userEvent.setup().click(screen.getByTestId('backup-goal-open'))
    expect(useUIStore.getState().solverBlockRequest).toBeTruthy()
  })

  it('shows no candidate block, and no read error, on a site without a data-centre load', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><BackupAndPowerCard /></QueryClientProvider>)
    await screen.findByTestId('backup-and-power')
    await waitFor(() => expect(campusApi.getDcLoad).toHaveBeenCalled())
    await waitFor(() => expect(client.isFetching()).toBe(0))
    expect(screen.queryByTestId('dc-candidate-load-error')).toBeNull()
  })

  it('keeps the candidate block on a data-centre site', async () => {
    vi.spyOn(resultsApi, 'getEhTemplate').mockResolvedValue(
      { dc_load: { spec: { phases: [], backup: { mode: 'diesel' } } } } as never)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><BackupAndPowerCard /></QueryClientProvider>)
    // The read is mocked to fail: the block's own alert shows it is mounted.
    expect(await screen.findByTestId('dc-candidate-load-error')).toBeTruthy()
  })
})
