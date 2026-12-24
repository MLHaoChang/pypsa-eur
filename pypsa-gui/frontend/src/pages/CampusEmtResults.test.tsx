// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { EmtResults, emtCountLine, emtRefusal, plantRatingsLine } from './CampusEmtResults'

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
  it('words the plant-ratings note, and shows none for an unrated pack', () => {
    expect(plantRatingsLine('match campus plant PV1')).toBe("Plant ratings: from the campus's declared plant, unit PV1.")
    expect(plantRatingsLine('not checked: this campus does not declare its plant'))
      .toBe('Plant ratings: not checked, because the campus does not declare its plant.')
    expect(plantRatingsLine(undefined)).toBeNull()
    expect(plantRatingsLine('')).toBeNull()
    // an unknown value is never shown raw
    expect(plantRatingsLine('some_new_state')).toBe('Plant ratings: not stated in this judgment.')
    expect(plantRatingsLine('match campus plant ')).toBe('Plant ratings: not stated in this judgment.')
  })

  it('words the plant-ratings mismatch refusal with a next step', () => {
    const err = { response: { data: { detail: { error_kind: 'campus_plant_ratings_mismatch', message: 'x' } } } }
    expect(emtRefusal(err)).toBe(
      "The EMT results were run with other plant ratings than the campus declares. Run the EMT cases again with the campus's plant, then upload them.")
  })

  it('shows the plant-ratings note under the counts only for a rated pack', async () => {
    api.judgment.mockResolvedValue(judged({ header: { plant_ratings: 'not checked: this campus does not declare its plant' } }))
    renderIt()
    expect((await screen.findByTestId('emt-plant-b1')).textContent).toBe(
      'Plant ratings: not checked, because the campus does not declare its plant.')
    cleanup()
    api.judgment.mockResolvedValue(judged())
    renderIt()
    await screen.findByTestId('emt-counts-b1')
    expect(screen.queryByTestId('emt-plant-b1')).toBeNull()
  })

  it('says above the counts that the pack was incomplete', async () => {
    api.judgment.mockResolvedValue(judged({ header: { incomplete: { no_governor: ['GEN1'], why: 'x' } } }))
    renderIt()
    const warning = await screen.findByTestId('emt-incomplete-b1')
    expect(warning.textContent).toBe('This case was written with no governor for “GEN1”. Checks of active power and frequency that would pass are therefore not judged; a fail stays a fail.')
    expect(warning.compareDocumentPosition(screen.getByTestId('emt-counts-b1'))).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    cleanup()
    api.judgment.mockResolvedValue(judged())
    renderIt()
    await screen.findByTestId('emt-counts-b1')
    expect(screen.queryByTestId('emt-incomplete-b1')).toBeNull()
  })

  it('says "no result file" only for a case without a judged check', async () => {
    api.judgment.mockResolvedValue(judged({ cases: [
      { case_id: 1, kind: 'fault', status: 'unknown', detail: '', rows: [] },
      { case_id: 2, kind: 'fault', status: 'unknown', detail: '', rows: [{ status: 'pass' }, { status: 'unknown' }] },
      { case_id: 3, kind: 'fault', status: 'unknown', detail: 'No rated power for the plant.', rows: [{ status: 'unknown' }] },
    ] }))
    renderIt()
    expect((await screen.findByTestId('emt-case-b1-1')).textContent).toContain('No result file for this case.')
    expect(screen.getByTestId('emt-case-b1-2').textContent).toMatch(/not judgedNot every check of this case could be judged\.$/)
    expect(screen.getByTestId('emt-case-b1-3').textContent).toMatch(/not judgedNo rated power for the plant\.$/)
  })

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
    // another bundle holds the run's judgment: Judge is enabled and no false "upload first" reason shows
    expect((screen.getByText('Judge') as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByText('Upload EMT results first.')).toBeNull()
  })

  it('says a stale judgment is out of date', async () => {
    api.judgment.mockResolvedValue(judged({ stale: true }))
    renderIt()
    expect(await screen.findByTestId('emt-stale-b1')).toBeTruthy()
  })

  it('says it could not read the judgment and offers Try again', async () => {
    api.judgment.mockRejectedValueOnce(new Error('x')).mockResolvedValue(judged())
    renderIt()
    expect(await screen.findByText(/could not be read\. Try again in a moment/)).toBeTruthy()
    await userEvent.click(screen.getByText('Try again'))
    expect(await screen.findByTestId('emt-counts-b1')).toBeTruthy()
  })

  it('a stale judgment with 3 pass and 0 fail says it is out of date, first', async () => {
    api.judgment.mockResolvedValue(judged({ stale: true, cases: [1, 2, 3].map(i => ({ case_id: i, kind: 'k', status: 'pass', detail: '' })) }))
    renderIt()
    const stale = await screen.findByTestId('emt-stale-b1')
    expect(stale.textContent).toBe('Out of date: the results or the run changed after this judgment. Judge again to update it.')
    expect(stale.compareDocumentPosition(screen.getByTestId('emt-counts-b1')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('a judgment with no cases passes nothing', async () => {
    api.judgment.mockResolvedValue(judged({ cases: [] }))
    renderIt()
    expect(await screen.findByTestId('emt-empty-b1')).toBeTruthy()
    expect(screen.getByTestId('emt-counts-b1').textContent).toBe('0 pass · 0 fail · 0 not judged')
  })

  it('before any judgment the button reads Judge, is disabled and says why', async () => {
    api.judgment.mockResolvedValue({ has_judgment: false })
    renderIt()
    await screen.findByText(/No EMT results judged/)
    expect((screen.getByText('Judge') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('Upload EMT results first.')).toBeTruthy()
    expect(screen.getByText(/Files: <case id>\.csv, \.inf, \.out, \.status\.txt/)).toBeTruthy()
  })

  it('folds more than 5 cases behind "(N more) Show all"', async () => {
    api.judgment.mockResolvedValue(judged())
    renderIt()
    await screen.findByTestId('emt-counts-b1')
    expect(screen.queryByTestId('emt-case-b1-6')).toBeNull()
    await userEvent.click(screen.getByText('(1 more) Show all'))
    expect(screen.getByTestId('emt-case-b1-6')).toBeTruthy()
  })

  it('pins the refusal sentence of every known error kind', () => {
    const kinds = ['campus_results_too_many', 'campus_result_too_large', 'campus_results_too_large', 'campus_run_in_progress',
      'campus_pack_results_link', 'campus_judgment_unavailable', 'campus_judgment_unreadable']
    const sentences = kinds.map(k => emtRefusal({ response: { data: { detail: { error_kind: k } } } }))
    expect(new Set(sentences).size).toBe(kinds.length)
    sentences.forEach(t => { expect(t).not.toMatch(/campus_|;/) })
    expect(sentences[3]).toBe('A grid study is running. Upload again when it has finished.')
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

  it('says Uploading and judging… during an upload', async () => {
    api.judgment.mockResolvedValue({ has_judgment: false })
    api.uploadEmtResults.mockReturnValue(new Promise(() => {}))
    renderIt()
    await screen.findByText(/No EMT results judged/)
    await userEvent.upload(screen.getByTestId('emt-files-b1'), new File(['x'], '1.csv'))
    expect((await screen.findByRole('status')).textContent).toBe('Uploading and judging…')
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
