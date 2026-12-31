import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { useUIStore } from '../store/uiStore'
import TimeSeriesManager from './TimeSeriesManager'

vi.mock('../api/network', () => {
  const meta = { has_profile: true, rows: 2, peak: 3, mean: 2, sum: 4 }
  return { networkApi: new Proxy({
    getLoads: async () => [{ name: 'East', bus: 'A' }, { name: 'West', bus: 'B' }],
    getLoadProfiles: async () => ({ East: meta, West: meta }),
    getGenerators: async () => [],
    getLinks: async () => [],
    getSnapshots: async () => ({ count: 0 }),
    getTimeseries: async () => ({ index: [], columns: [], data: [] }),
  } as Record<string, unknown>, { get: (target, key: string) => target[key] ?? (async () => ({})) }) }
})

const initial = useUIStore.getState()
afterEach(() => useUIStore.setState(initial))

it.each(['keyboard', 'mouse'])('selects profiles by %s and marks only the current row', async input => {
  const user = userEvent.setup()
  useUIStore.setState({ currentProject: 'Site', timeSeriesFocus: null })
  render(<QueryClientProvider client={new QueryClient()}><TimeSeriesManager /></QueryClientProvider>)
  const table = await screen.findByRole('table')
  const east = within(table).getByRole('button', { name: 'East' })
  const west = within(table).getByRole('button', { name: 'West' })
  const checkSelection = (button: HTMLElement) => {
    const selected = table.querySelectorAll('tr[aria-current="true"]')
    expect(selected).toHaveLength(1)
    expect(selected[0]).toBe(button.closest('tr'))
  }
  if (input === 'keyboard') {
    east.focus()
    await user.keyboard('{Enter}')
    checkSelection(east)
    await user.tab()
    expect(document.activeElement).toBe(west)
    await user.keyboard('{Enter}')
  } else {
    await user.click(east)
    checkSelection(east)
    await user.click(within(table).getByText('B'))
  }
  checkSelection(west)
})
