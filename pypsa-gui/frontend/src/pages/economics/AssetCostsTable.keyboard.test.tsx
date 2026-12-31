import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { useUIStore } from '../../store/uiStore'
import AssetCostsTable from './AssetCostsTable'

vi.mock('../../api/assetSchema', () => ({
  assetSchemaApi: { costs: async () => ({ assets: ['East', 'West'].map(name => ({
    component: 'Generator', name, basis: 'EUR/MW', parts: [], provenance: {},
  })) }) },
}))
vi.mock('../../layout/properties/cardKit', () => ({ useGlobalDefaultLifetime: () => 25 }))

const initial = useUIStore.getState()
afterEach(() => useUIStore.setState(initial))

it('opens each asset exactly once by keyboard, button click or row click', async () => {
  const user = userEvent.setup()
  const open = vi.fn()
  useUIStore.setState({ currentProject: 'Site', setSelectedComponent: open })
  render(<QueryClientProvider client={new QueryClient()}><AssetCostsTable /></QueryClientProvider>)
  for (const name of ['East', 'West']) {
    const row = await screen.findByTestId('asset-cost-Generator-' + name)
    const button = within(row).getByRole('button', { name })
    await user.tab()
    expect(document.activeElement).toBe(button)
    await user.keyboard('{Enter}')
    expect(open).toHaveBeenCalledExactlyOnceWith({ type: 'Generator', name })
    await user.click(button)
    expect(open).toHaveBeenCalledTimes(2)
    await user.click(within(row).getByText('not priced'))
    expect(open).toHaveBeenCalledTimes(3)
    open.mockClear()
    button.focus()
  }
})
