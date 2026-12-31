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

it('selects uploaded profiles from their name or row and marks only the current row', async () => {
  const user = userEvent.setup()
  useUIStore.setState({ currentProject: 'Site', timeSeriesFocus: null })
  render(<QueryClientProvider client={new QueryClient()}><TimeSeriesManager /></QueryClientProvider>)
  const table = await screen.findByRole('table')
  const east = within(table).getByRole('button', { name: 'East' })
  const west = within(table).getByRole('button', { name: 'West' })
  const current = () => Array.from(table.querySelectorAll('tr[aria-current="true"]'))
  east.focus()
  await user.keyboard('{Enter}')
  expect(current()).toEqual([east.closest('tr')])
  await user.tab()
  expect(document.activeElement).toBe(west)
  await user.keyboard('{Enter}')
  expect(current()).toEqual([west.closest('tr')])
  await user.click(east)
  expect(current()).toEqual([east.closest('tr')])
  await user.click(within(table).getByText('B'))
  expect(current()).toEqual([west.closest('tr')])
})
