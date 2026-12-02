// Listbox semantics for the ⌘K palette: roles, aria-selected, aria-activedescendant.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import CommandPalette from './CommandPalette'
import { useUIStore } from '../store/uiStore'
import { fetchLocalSettings } from '../api/localSettings'
import { fetchLLMSettingsOrNull } from '../api/llmSettings'
import { setAuthEnabled } from '../auth/config'

vi.mock('../api/localSettings', async (orig) => ({
  ...(await orig<typeof import('../api/localSettings')>()),
  fetchLocalSettings: vi.fn(),
}))
vi.mock('../api/llmSettings', async (orig) => ({
  ...(await orig<typeof import('../api/llmSettings')>()),
  fetchLLMSettingsOrNull: vi.fn(),
}))

beforeEach(() => {
  setAuthEnabled(false)
  vi.mocked(fetchLocalSettings).mockResolvedValue(null)
  vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
})

function renderPalette() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  useUIStore.setState({ paletteMode: 'all' })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><CommandPalette /></MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('CommandPalette listbox semantics', () => {
  it('exposes combobox, listbox, groups and options', async () => {
    renderPalette()
    const input = screen.getByRole('combobox')
    const list = screen.getByRole('listbox')
    expect(input.getAttribute('aria-controls')).toBe(list.id)
    const groups = within(list).getAllByRole('group')
    expect(groups.length).toBeGreaterThan(0)
    groups.forEach(g => expect(g.getAttribute('aria-label')).toBeTruthy())
    const options = within(list).getAllByRole('option')
    expect(options.filter(o => o.getAttribute('aria-selected') === 'true')).toHaveLength(1)
    expect(input.getAttribute('aria-activedescendant')).toBe(options[0].id)
    // No nested interactive content: the option is itself the row control.
    options.forEach(o => expect(o.querySelector('button, a, input, [tabindex]')).toBeNull())
  })

  it('moves aria-activedescendant and aria-selected on ArrowDown', async () => {
    const user = userEvent.setup()
    renderPalette()
    const input = screen.getByRole('combobox')
    const options = screen.getAllByRole('option')
    await user.keyboard('{ArrowDown}')
    expect(input.getAttribute('aria-activedescendant')).toBe(options[1].id)
    expect(options[1].getAttribute('aria-selected')).toBe('true')
    expect(options[0].getAttribute('aria-selected')).toBe('false')
  })
})
