// E6-04: a too small critical bus the app set is corrected on opening, once, with an undo.
import { act, render, screen, waitFor, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Toaster, toast } from 'react-hot-toast'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { campusApi } from '../api/campusElectrical'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import { CriticalBusCorrection } from './CriticalBusCorrection'

const row = (extra = {}) => ({ template: 'eh_datacenter', inputs: [{ key: 'critical_share', label: 'Critical share', value: 0.75,
  unit: 'fraction', source: 'template default', notice: 'Too small.', notice_fix: true, ...extra }] }) as never
let revision = 1
let depth = 1
const put = vi.spyOn(campusApi, 'setDcLoad')
const get = vi.spyOn(campusApi, 'getDcLoad')
const save = vi.hoisted(() => vi.fn(async () => true))
vi.mock('../utils/projectActions', async original => ({ ...await original<object>(), saveProjectQuietly: save }))
const undo = vi.spyOn(networkApi, 'undo')
vi.spyOn(networkApi, 'undoInfo').mockImplementation(async () => ({ depth, network_revision: revision }) as never)

function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><CriticalBusCorrection /><Toaster /></QueryClientProvider>)
}
const settled = () => act(() => new Promise<void>(r => { setTimeout(r, 30) }))

beforeEach(() => {
  revision = 1; depth = 1; save.mockClear()
  put.mockReset().mockResolvedValue({ spec: {}, series_changed: true, critical_bus: { before_mw: 35.1, after_mw: 37.1, short_mw: 2 } })
  get.mockReset().mockResolvedValue(row()); undo.mockReset().mockResolvedValue({ undone: true, remaining: 0 })
  useUIStore.setState({ currentProject: 'dc', readOnly: false })
})
afterEach(() => { act(() => { toast.remove() }) })

describe('CriticalBusCorrection', () => {
  it('asks once, says what moved, saves, and undoes', async () => {
    open()
    expect(await screen.findByText(/Corrected on opening\..*35\.1 MW before, 37\.1 MW now.*out of date/)).toBeTruthy()
    expect(put.mock.calls).toEqual([['dc', { correct_on_opening: true }]])
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(undo).toHaveBeenCalledTimes(1))
    await settled()
    expect(put).toHaveBeenCalledTimes(1)
    expect(save.mock.calls).toEqual([['dc'], ['dc']])
  })

  it.each([
    ['a typed share', row({ source: 'user' }), false],
    ['no room beside the curtailable share', row({ notice_fix: false }), false],
    ['a share that suffices', row({ notice: undefined }), false],
    ['no data centre', null as never, false],
    ['read-only', row(), true],
  ])('leaves %s alone', async (_name, data, readOnly) => {
    get.mockResolvedValue(data); useUIStore.setState({ readOnly })
    open(); await settled()
    expect(get).toHaveBeenCalled()
    expect(put).not.toHaveBeenCalled()
  })

  it('says nothing when the server had nothing to correct', async () => {
    put.mockResolvedValue({ spec: {}, series_changed: false })
    open(); await settled()
    expect(put).toHaveBeenCalledTimes(1)
    expect(screen.queryByText(/Corrected/)).toBeNull()
    expect(save).not.toHaveBeenCalled()
  })

  it('does not save an edit made in between', async () => {
    depth = 2
    open()
    expect(await screen.findByText(/Corrected on opening/)).toBeTruthy()
    await settled()
    expect(save).not.toHaveBeenCalled()
  })

  it('a refusal says nothing and is not repeated', async () => {
    put.mockRejectedValue(new Error('409'))
    open(); await settled()
    expect(put).toHaveBeenCalledTimes(1)
    expect(screen.queryByText(/Corrected/)).toBeNull()
  })

  it('does not undo somebody else\'s later edit', async () => {
    open()
    const button = await screen.findByRole('button', { name: 'Undo' })
    revision = 2
    fireEvent.click(button)
    expect(await screen.findByText(/changed since/)).toBeTruthy()
    expect(undo).not.toHaveBeenCalled()
  })
})
