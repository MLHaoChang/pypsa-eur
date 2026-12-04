// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { EmtResults, emtCountLine, emtRefusal } from './CampusEmtResults'

const api = vi.hoisted(() => ({ judgment: vi.fn(), uploadEmtResults: vi.fn(), judgeEmtPack: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const judged = (over = {}) => ({
  has_judgment: true, bundle: 'b1', judged_at: '2026-12-01T10:00:00+00:00', stale: false, run_stale: false,
  status_counts: { pass: 2, fail: 1, unknown: 3 },
  cases: [
    { case_id: 1, kind: 'fault', status: 'pass', detail: '' },
    { case_id: 2, kind: 'fault', status: 'pass', detail: '' },
    { case_id: 3, kind: 'fault', status: 'fail', detail: 'voltage below the limit' },
    { case_id: 4, kind: 'fault', status: 'unknown', detail: 'no result file' },
    { case_id: 5, kind: 'fault', status: 'unknown', detail: 'no result file' },
    { case_id: 6, kind: 'fault', status: 'weird', detail: '' },
  ], ...over,
})

function renderIt(bundle = 'b1') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><EmtResults name="Hub A" bundle={bundle} /></QueryClientProvider>)
}
beforeEach(() => { vi.clearAllMocks() })
afterEach(() => cleanup())

describe('EMT results of one PSS/E bundle', () => {
  it('reads the counts as "2 pass · 1 fail · 3 not judged"', () => {
    expect(emtCountLine(judged().cases)).toBe('2 pass · 1 fail · 3 not judged')
  })

  it('shows the counts, the chip key and the not-judged reason', async () => {
    api.judgment.mockResolvedValue(judged())
    renderIt()
    expect((await screen.findByTestId('emt-counts-b1')).textContent).toBe('2 pass · 1 fail · 3 not judged')
    expect(screen.getByTestId('emt-key-b1').textContent).toContain('not judged')
    expect(screen.getByTestId('emt-case-b1-4').textContent).toContain('no result file')
    expect(screen.getByTestId('emt-case-b1-3').textContent).toContain('voltage below the limit')
  })

  it('shows another bundle\'s judgment on that bundle only', async () => {
    api.judgment.mockResolvedValue(judged({ bundle: 'other' }))
    renderIt()
    expect(await screen.findByText(/No EMT results judged for this case yet/)).toBeTruthy()
    expect(screen.queryByTestId('emt-counts-b1')).toBeNull()
  })

  it('says a stale judgment is out of date', async () => {
    api.judgment.mockResolvedValue(judged({ stale: true }))
    renderIt()
    expect(await screen.findByTestId('emt-stale-b1')).toBeTruthy()
  })

  it('uploads the chosen files for this bundle and shows the new judgment', async () => {
    api.judgment.mockResolvedValue({ has_judgment: false })
    api.uploadEmtResults.mockResolvedValue(judged())
    renderIt()
    await screen.findByText(/No EMT results judged/)
    const f = new File(['t,v\n0,1\n'], '3.csv', { type: 'text/csv' })
    await userEvent.upload(screen.getByTestId('emt-files-b1'), f)
    await waitFor(() => expect(api.uploadEmtResults).toHaveBeenCalledWith('Hub A', 'b1', [f]))
    expect(await screen.findByTestId('emt-counts-b1')).toBeTruthy()
  })

  it('judges again on the stored results', async () => {
    api.judgment.mockResolvedValue(judged())
    api.judgeEmtPack.mockResolvedValue(judged({ cases: [{ case_id: 1, kind: 'fault', status: 'fail', detail: 'x' }] }))
    renderIt()
    await userEvent.click(await screen.findByText('Judge again'))
    await waitFor(() => expect(api.judgeEmtPack).toHaveBeenCalledWith('Hub A', 'b1'))
    await waitFor(() => expect(screen.getByTestId('emt-counts-b1').textContent).toBe('0 pass · 1 fail · 0 not judged'))
  })

  it('refuses in fixed words with a next step, without the key or the exception', async () => {
    api.judgment.mockResolvedValue({ has_judgment: false })
    api.uploadEmtResults.mockRejectedValue({ response: { data: { detail: { error_kind: 'campus_run_in_progress', message: 'a campus study is running; judge' } } } })
    renderIt()
    await screen.findByText(/No EMT results judged/)
    await userEvent.upload(screen.getByTestId('emt-files-b1'), new File(['x'], '1.csv'))
    const t = (await screen.findByTestId('emt-refusal-b1')).textContent ?? ''
    expect(t).toMatch(/Upload again when it has finished/)
    expect(t).not.toMatch(/campus_|_/)
  })

  it('falls back to one fixed sentence for an unknown refusal', () => {
    expect(emtRefusal(new Error('boom'))).toMatch(/upload again\.$/)
    expect(emtRefusal({ response: { data: { detail: { error_kind: 'x_y' } } } })).not.toContain('x_y')
  })
})
