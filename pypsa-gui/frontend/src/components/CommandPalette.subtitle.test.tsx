// ux-general walkthrough 01: the "Currently: ..." subtitles of the theme,
// density and mode entries show readable words, not raw store values.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import CommandPalette from './CommandPalette'
import { useUIStore } from '../store/uiStore'
import { fetchLocalSettings } from '../api/localSettings'
import { fetchLLMSettingsOrNull } from '../api/llmSettings'

vi.mock('../api/localSettings', async (orig) => ({
  ...(await orig<typeof import('../api/localSettings')>()),
  fetchLocalSettings: vi.fn(),
}))
vi.mock('../api/llmSettings', async (orig) => ({
  ...(await orig<typeof import('../api/llmSettings')>()),
  fetchLLMSettingsOrNull: vi.fn(),
}))

beforeEach(() => {
  vi.mocked(fetchLocalSettings).mockResolvedValue(null)
  vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
})
afterEach(() => vi.restoreAllMocks())

function renderPalette() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  useUIStore.setState({ paletteMode: 'all' })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><CommandPalette /></MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('CommandPalette — "Currently" subtitles', () => {
  it('capitalises theme, density and mode', () => {
    useUIStore.setState({ theme: 'light', density: 'comfortable', uiMode: 'guided' })
    renderPalette()
    expect(screen.getByText('Currently: Light')).toBeTruthy()
    expect(screen.getByText('Currently: Comfortable')).toBeTruthy()
    expect(screen.getByText('Currently: Guided')).toBeTruthy()
  })

  it('follows the store for the other values', () => {
    useUIStore.setState({ theme: 'dark', density: 'compact', uiMode: 'expert' })
    renderPalette()
    expect(screen.getByText('Currently: Dark')).toBeTruthy()
    expect(screen.getByText('Currently: Compact')).toBeTruthy()
    expect(screen.getByText('Currently: Expert')).toBeTruthy()
  })
})
