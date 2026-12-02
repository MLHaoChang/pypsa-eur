// pio/12: Ctrl K leaves out the network-only entries on a Study project.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import CommandPalette from './CommandPalette'
import { useUIStore } from '../store/uiStore'
import { fetchLocalSettings } from '../api/localSettings'
import { fetchLLMSettingsOrNull } from '../api/llmSettings'

const kind = vi.hoisted(() => ({ isStudy: false }))
vi.mock('../hooks/useOpenProjectKind', () => ({ useOpenProjectIsStudy: () => kind.isStudy }))
vi.mock('../api/localSettings', async (orig) => ({
  ...(await orig<typeof import('../api/localSettings')>()), fetchLocalSettings: vi.fn(),
}))
vi.mock('../api/llmSettings', async (orig) => ({
  ...(await orig<typeof import('../api/llmSettings')>()), fetchLLMSettingsOrNull: vi.fn(),
}))

const NETWORK_ONLY = ['Open solve queue', 'Open solver settings', 'Open model horizon', 'Open issues panel']

function renderPalette() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  useUIStore.setState({ paletteMode: 'all', currentProject: 'Demo' })
  return render(
    <QueryClientProvider client={qc}><MemoryRouter><CommandPalette /></MemoryRouter></QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.mocked(fetchLocalSettings).mockResolvedValue(null)
  vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
})

describe('CommandPalette network-only entries', () => {
  it('are offered on an ordinary project', () => {
    kind.isStudy = false
    renderPalette()
    for (const t of NETWORK_ONLY) expect(screen.getByText(t)).toBeTruthy()
  })

  it('are left out on a Study', () => {
    kind.isStudy = true
    renderPalette()
    expect(screen.getByText('Projects home')).toBeTruthy()
    for (const t of NETWORK_ONLY) expect(screen.queryByText(t)).toBeNull()
  })
})
