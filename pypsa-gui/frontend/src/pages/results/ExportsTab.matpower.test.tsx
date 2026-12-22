// The Exports tab says beside the MATPOWER row what the downloaded file does not hold.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { useUIStore } from '../../store/uiStore'
import { client } from '../../api/client'
import ExportsTab from './ExportsTab'

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))

function open() {
  useUIStore.setState({ uiMode: 'expert', currentProject: null, projectName: 'p' })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ExportsTab /></QueryClientProvider>)
  fireEvent.click(screen.getByRole('radio', { name: /MATPOWER/ }))
  return screen.getByTestId('handoff-exports')
}

beforeEach(() => {
  globalThis.URL.createObjectURL = vi.fn(() => 'blob:x')
  globalThis.URL.revokeObjectURL = vi.fn()
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

describe('Exports › MATPOWER', () => {
  it.each([
    ['{"Link": 2, "series": 1}', 'Not in the file: 2 links and 1 time series.'],
    ['{"Carrier": 4, "Link": 1, "series": 2}', 'Not in the file: 4 carriers, 1 link and 2 time series.'],
    ['{}', ''],
    [undefined, ''],
  ])('with the header %s it says "%s"', async (header, said) => {
    vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']), headers: { 'x-not-carried': header } })
    const tab = open()
    fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Downloaded p.m'))
    expect(within(tab).getByRole('status').textContent).toBe(said)
    fireEvent.click(within(tab).getByRole('radio', { name: /NetCDF/ }))
    await waitFor(() => expect(within(tab).getByRole('status').textContent).toBe(''))
  })

  it.each([
    [{}, 'The file holds one hour of 24: 2030-01-05 18:00, with the highest demand, 12.35 MW. Not in the file: 1 time series.'],
    [{ period: 2040, highest: false }, 'The file holds one hour of 24: 2030-01-05 18:00 of period 2040, with a demand of 12.35 MW. Not in the file: 1 time series.'],
    [{ snapshots: 1 }, 'Not in the file: 1 time series.'],
  ])('says which snapshot the file holds (%j)', async (more, said) => {
    const hour = { snapshot: '2030-01-05T18:00:00', period: null, demand_mw: 12.3456, highest: true, snapshots: 24, ...more }
    vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']),
      headers: { 'x-not-carried': '{"series": 1}', 'x-exported-snapshot': JSON.stringify(hour) } })
    const tab = open()
    fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    await waitFor(() => expect(within(tab).getByRole('status').textContent).toBe(said))
  })

  it('asks for the highest demand, or for the hour that was entered, and says why it was refused', async () => {
    const get = vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']), headers: {} })
    const tab = open()
    const download = () => fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    download()
    await waitFor(() => expect(get.mock.calls.at(-1)![1]!.params).toEqual({ snapshot: undefined }))
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    fireEvent.change(within(tab).getByLabelText(/Hour/), { target: { value: '2030-01-01T02:00' } })
    get.mockRejectedValue({ response: { status: 422, data: new Blob(['{"detail": "The network has no such snapshot."}']) } })
    download()
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('The network has no such snapshot.'))
    expect(get.mock.calls.at(-1)![1]!.params).toEqual({ snapshot: '2030-01-01T02:00' })
  })
})
