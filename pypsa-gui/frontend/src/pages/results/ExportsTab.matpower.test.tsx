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
    ['{"Load": 1, "series": 1}', 'The demand of 1 load is missing, because this file can\'t hold loads given by the hour. Also not in the file: 1 time series.'],
    ['{"Carrier": 4, "Link": 1, "Load": 11, "series": 2}', "The demand of 11 loads is missing, because this file can't hold loads given by the hour. Also not in the file: 4 carriers, 1 link and 2 time series."],
    ['{"Load": 2}', "The demand of 2 loads is missing, because this file can't hold loads given by the hour."],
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
})
