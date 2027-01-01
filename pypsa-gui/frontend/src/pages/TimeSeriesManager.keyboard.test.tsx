import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import TimeSeriesManager from './TimeSeriesManager'

const readProfile = vi.hoisted(() => vi.fn(async () => ({ index: [], columns: [], data: [] })))
vi.mock('../api/network', async original => ({
  ...await original<typeof import('../api/network')>(),
  networkApi: { getTimeseries: readProfile },
}))

const initial = useUIStore.getState()
afterEach(() => {
  // A project reset while the editor is mounted can refetch the last selected profile.
  cleanup()
  useUIStore.setState(initial)
  readProfile.mockClear()
})

it.each(['keyboard', 'mouse'])('selects profiles by %s and marks only the current row', async input => {
  const user = userEvent.setup()
  useUIStore.setState({ currentProject: 'Site', timeSeriesFocus: null })
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
  const meta = { has_profile: true, rows: 2, peak: 3, mean: 2, sum: 4 }
  client.setQueryData(nk('Site', 'loads'), [{ name: 'East', bus: 'A' }, { name: 'West', bus: 'B' }])
  client.setQueryData(nk('Site', 'load_profiles'), { East: meta, West: meta })
  for (const key of ['generators', 'links']) client.setQueryData(nk('Site', key), [])
  for (const key of ['generator_profiles', 'link_profiles', 'undoInfo']) client.setQueryData(nk('Site', key), {})
  client.setQueryData(nk('Site', 'snapshots'), { count: 0 })
  render(<QueryClientProvider client={client}><TimeSeriesManager /></QueryClientProvider>)
  const table = screen.getByRole('table')
  const east = within(table).getByRole('button', { name: 'East' })
  const west = within(table).getByRole('button', { name: 'West' })
  const checkSelection = (button: HTMLElement) => {
    const selected = table.querySelectorAll('tr[aria-current="true"]')
    expect(selected).toHaveLength(1)
    expect(selected[0]).toBe(button.closest('tr'))
    expect(readProfile).toHaveBeenCalledExactlyOnceWith('loads', 'p_set', [button.textContent])
    readProfile.mockClear()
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
