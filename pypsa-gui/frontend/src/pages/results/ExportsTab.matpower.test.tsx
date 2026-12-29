// The Exports tab says beside the MATPOWER row what the downloaded file does not hold.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { useUIStore } from '../../store/uiStore'
import { client } from '../../api/client'
import { networkApi } from '../../api/network'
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
  vi.spyOn(networkApi, 'getInvestmentPeriods').mockResolvedValue({ periods: [], weightings: [] })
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
    [{}, 'The file holds one of 24 time steps: 2030-01-05 18:00, with the highest demand, 12.35 MW. Not in the file: 1 link.'],
    [{ period: 2040, highest: false }, 'The file holds one of 24 time steps: 2030-01-05 18:00 of period 2040, with a demand of 12.35 MW. Not in the file: 1 link.'],
    [{ snapshots: 1, loads_without_figure: 1 }, '1 load has no figure for that hour; what is missing counts as 0. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, loads_without_figure: 2 }, '2 loads have no figure for that hour; what is missing counts as 0. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, assumed_ratings: 1, unrated: 1 }, '1 branch has only an assumed rating; the file gives it no limit. 1 line has a rating of 0, which in this format is no limit; the file names it. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, assumed_ratings: 4, unrated: 5 }, '4 branches have only an assumed rating; the file gives them no limit. 5 lines have a rating of 0, which in this format is no limit; the file names them. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, assumed_ratings: 0, unrated: 6 }, '6 lines have a rating of 0, which in this format is no limit; the file names the first five. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1 }, 'Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, assumed_output: 2, extendable: true }, 'Generators without a fixed output are set to half of what they can deliver in that hour; this is not a result. Sizes are the entered ones, because there is no up-to-date run. Run the project first to get the sizes it chooses. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, extendable: true, solved_sizes: true, not_built: 0 }, 'Sizes are the ones the last run chose. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, extendable: true, solved_sizes: true, not_built: 1 }, 'Sizes are the ones the last run chose. 1 part that the run did not build is switched off in the file. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, period: 2030, extendable: true, solved_sizes: true, not_built: 1 }, 'Sizes are the ones the last run chose. 1 part that the run did not build by 2030 is switched off in the file. Not in the file: 1 link and 1 time series.'],
    [{ snapshots: 1, extendable: true, solved_sizes: true, not_built: 3 }, 'Sizes are the ones the last run chose. 3 parts that the run did not build are switched off in the file. Not in the file: 1 link and 1 time series.'],
  ])('says which snapshot the file holds (%j)', async (more, said) => {
    const hour = { snapshot: '2030-01-05T18:00:00', period: null, demand_mw: 12.3456, highest: true, snapshots: 24, ...more }
    vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']),
      headers: { 'x-not-carried': '{"Link": 1, "series": 1}', 'x-exported-snapshot': JSON.stringify(hour) } })
    const tab = open()
    fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    await waitFor(() => expect(within(tab).getByRole('status').textContent).toBe(said))
  })

  it('warns about a load with a gap in the hour', async () => {
    const hour = { snapshot: '2030-01-05T18:00:00', period: null, demand_mw: 1, highest: true, snapshots: 24, loads_without_figure: 1 }
    vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']), headers: { 'x-exported-snapshot': JSON.stringify(hour) } })
    const tab = open()
    fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    await waitFor(() => expect(within(tab).getByRole('status').textContent).toContain('1 load has no figure'))
    expect(within(tab).getByRole('status').className).toContain('text-warn')
    expect(within(tab).getByText(/The file holds one of/).textContent).not.toContain('no figure')
  })

  it('offers the period where the network has several', async () => {
    vi.mocked(networkApi.getInvestmentPeriods).mockResolvedValue({ periods: [2030, 2040], weightings: [] })
    const get = vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']), headers: {} })
    const tab = open()
    fireEvent.change(await within(tab).findByLabelText(/Period/), { target: { value: '2040' } })
    fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    await waitFor(() => expect(get.mock.calls.at(-1)![1]!.params).toEqual({ snapshot: undefined, period: '2040' }))
  })

  it('asks for the highest demand, or for the hour that was entered, and says why it was refused', async () => {
    const get = vi.spyOn(client, 'get').mockResolvedValue({ data: new Blob(['x']), headers: {} })
    const tab = open()
    const download = () => fireEvent.click(within(tab).getByRole('button', { name: /Download File/ }))
    download()
    await waitFor(() => expect(get.mock.calls.at(-1)![1]!.params).toEqual({ snapshot: undefined, period: undefined }))
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    fireEvent.change(within(tab).getByLabelText(/Hour/), { target: { value: '2030-01-01T02:00' } })
    get.mockRejectedValue({ response: { status: 422, data: new Blob(['{"detail": "The network has no such snapshot."}']) } })
    download()
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('The network has no such snapshot.'))
    expect(get.mock.calls.at(-1)![1]!.params).toEqual({ snapshot: '2030-01-01T02:00', period: undefined })
    expect(within(tab).queryByLabelText(/Period/)).toBeNull()
  })
})
