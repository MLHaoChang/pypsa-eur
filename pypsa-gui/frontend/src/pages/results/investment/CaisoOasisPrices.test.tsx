import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { marketPricesApi, type ProjectMarketPrices } from '../../../api/marketPrices'
import { CaisoOasisPrices } from './CaisoOasisPrices'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'

vi.mock('../../../api/marketPrices', () => ({
  marketPricesApi: { project: vi.fn(), uploadCaisoOasis: vi.fn() },
}))
const api = vi.mocked(marketPricesApi)

const INFO: ProjectMarketPrices = {
  token_set: false, can_set_token: false, can_fetch: true, last_year: 2025, zones: [],
  pin_zone: null, chosen_zone: null, zone: null,
}
const RESULT = {
  ref: { id: 'caiso-dam-n1', version: 1, source: 'CAISO OASIS', hash: 'h' } as never,
  market: 'DAM' as const, node: 'N1', fetched: '2026-12-01', resolution: 'PT1H',
  first: '2026-11-30T08:00Z', last: '2026-12-01T07:00Z', rows: 24,
}

function show(info: Partial<ProjectMarketPrices> = {}) {
  api.project.mockResolvedValue({ ...INFO, ...info })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><CaisoOasisPrices /></QueryClientProvider>)
}
function fill() {
  fireEvent.change(screen.getByTestId('caiso-node'), { target: { value: 'N1' } })
  const f = new File(['a,b'], 'lmp.csv', { type: 'text/csv' })
  fireEvent.change(screen.getByTestId('caiso-file'), { target: { files: [f] } })
  return f
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', readOnly: false, readOnlyReason: 'writable' })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('CaisoOasisPrices', () => {
  it('stays disabled until a node and a file are chosen, then uploads and states the semantics', async () => {
    api.uploadCaisoOasis.mockResolvedValue(RESULT)
    const { container } = show()
    await screen.findByTestId('caiso-prices')
    const add = screen.getByTestId('caiso-add') as HTMLButtonElement
    expect(add.disabled).toBe(true)
    fireEvent.change(screen.getByTestId('caiso-date'), { target: { value: '2026-12-01' } })
    const f = fill()
    expect(add.disabled).toBe(false)
    fireEvent.click(add)
    const ok = await screen.findByTestId('caiso-landed')
    expect(api.uploadCaisoOasis).toHaveBeenCalledWith('Demo', 'DAM', 'N1', f, '2026-12-01')
    expect(ok.textContent).toContain('Stored as caiso-dam-n1 v1')
    expect(ok.textContent).toContain('day-ahead price, USD/MWh, nominal, hourly')
    expectAllButtonsNamed(container)
  })

  it('RTM is described as not a day-ahead price', async () => {
    show()
    await screen.findByTestId('caiso-prices')
    fireEvent.change(screen.getByTestId('caiso-market'), { target: { value: 'RTM' } })
    expect(screen.getByText(/RTM is stored as a real-time price \(not a day-ahead price\)/)).toBeTruthy()
  })

  it('a refused file shows the refusal message', async () => {
    api.uploadCaisoOasis.mockRejectedValue({ response: { data: { detail:
      { kind: 'caiso_bad_file', message: 'The file has no NODE column.' } } } })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    fireEvent.click(screen.getByTestId('caiso-add'))
    expect((await screen.findByTestId('caiso-refusal')).textContent).toBe('The file has no NODE column.')
    expect(screen.queryByTestId('caiso-landed')).toBeNull()
  })

  it('a viewer sees the controls disabled and why', async () => {
    show({ can_fetch: false })
    await screen.findByTestId('caiso-prices')
    expect((screen.getByTestId('caiso-prices') as HTMLFieldSetElement).disabled).toBe(true)
    expect((screen.getByTestId('caiso-add') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('caiso-blocked').textContent).toContain('view this project')
  })

  it('a read-only project disables the control too', async () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' })
    show()
    await screen.findByTestId('caiso-prices')
    fill()
    expect((screen.getByTestId('caiso-add') as HTMLButtonElement).disabled).toBe(true)
    await waitFor(() => expect(api.uploadCaisoOasis).not.toHaveBeenCalled())
  })
})
