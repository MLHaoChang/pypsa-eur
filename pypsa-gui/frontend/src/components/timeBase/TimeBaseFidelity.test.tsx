// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { AxiosError } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NOT_LINKED_KIND, type TimeBaseFidelity as Payload } from '../../api/timeBaseFidelity'
import { useUIStore } from '../../store/uiStore'
import TimeBaseFidelity from './TimeBaseFidelity'

const get = vi.fn()
vi.mock('../../api/client', () => ({ default: { get: (...a: unknown[]) => get(...a) } }))

export const payload: Payload = {
  n_days: 12, steps_linked: 288, steps_full: 8760, total_hours: 8760,
  metrics: [
    { id: 'severity', label: 'Energy from other sources', full: 69000, linked: 68760, error_pct: -0.347826, reason: null },
    { id: 'peak_net_load', label: 'Peak net load', full: 27, linked: 17, error_pct: -37.037, reason: null },
    { id: 'renewable_yield', label: 'Renewable yield', full: 0, linked: 0, error_pct: null, reason: 'Renewable yield: the full year figure is zero, so no error can be worked out.' },
  ],
  score: { value: 92, band: 'fair', basis: 'worst metric error', worst_metric: 'peak_net_load', worst_error_pct: 7.6, tolerance_pct: 3, fair_pct: 10, reason: null },
  stress_cases: [
    { id: 'best', name: 'Best', probability: 0.3, severity_mwh: 1200, peak_net_load_mw: 18, renewable_yield_mwh: 5 },
    { id: 'average', name: 'Average', probability: 0.4, severity_mwh: 1500, peak_net_load_mw: 20.5, renewable_yield_mwh: 5 },
    { id: 'worst', name: 'Worst', probability: 0.3, severity_mwh: 2100, peak_net_load_mw: 27, renewable_yield_mwh: 5 },
  ],
  duration_curves: {
    full: { hours: [1, 2, 3], net_load_mw: [27, 17, 7], total_hours: 8760 },
    linked: { hours: [100, 200], net_load_mw: [17, 7], total_hours: 8760 },
  },
  member_traces: [
    { id: 'best', name: 'Best', timestamps: ['a', 'b'], net_load_mw: [1, 2] },
    { id: 'average', name: 'Average', timestamps: ['a', 'b'], net_load_mw: [2, 3] },
    { id: 'worst', name: 'Worst', timestamps: ['a', 'b'], net_load_mw: [3, 4] },
  ],
  notes: ['Cost and storage throughput are not evaluated in this view. The score judges the net-load figures only.'],
}

function refusal(status: number, detail: unknown) {
  const e = new AxiosError('x')
  e.response = { status, data: { detail } } as never
  return e
}

function renderIt(mode: 'guided' | 'expert') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><TimeBaseFidelity mode={mode} /></QueryClientProvider>)
}

beforeEach(() => {
  get.mockReset()
  useUIStore.setState({ currentProject: 'p1' })
})

describe('Guided', () => {
  it('says what stands in for the year, scores it with a visible key and words the stress cases', async () => {
    get.mockResolvedValue({ data: payload })
    renderIt('guided')
    expect((await screen.findByTestId('time-base-headline')).textContent).toBe('12 days stand in for the year')
    expect(screen.getByTestId('time-base-score').textContent).toBe('Fidelity 92 of 100 · Fair')
    expect(screen.getByTestId('time-base-band-key').textContent).toBe('Good: within 3 % · Fair: within 10 % · Poor: beyond 10 %')
    const cases = screen.getByTestId('time-base-stress').querySelectorAll('li')
    expect(cases[0].textContent).toBe('Best, 30 % of years: other sources supply 1,200 MWh and the net load peaks at 18.0 MW.')
    expect(cases).toHaveLength(3)
    expect(screen.getByText(/not evaluated in this view/)).toBeTruthy()
    expect(screen.queryByTestId('time-base-errors')).toBeNull()
    expect(screen.queryByText(/linked representative days/i)).toBeNull()
    expect(get).toHaveBeenCalledWith('/projects/p1/time-base-fidelity')
  })

  it('shows the reason, not a score, when the server has none', async () => {
    get.mockResolvedValue({ data: { ...payload, score: { ...payload.score, value: null, band: null, worst_metric: null, worst_error_pct: null, reason: 'Renewable yield: the full year figure is zero.' } } })
    renderIt('guided')
    expect((await screen.findByTestId('time-base-no-score')).textContent).toContain('No score: Renewable yield')
    expect(screen.queryByTestId('time-base-score')).toBeNull()
  })
})

describe('Expert', () => {
  it('shows everything Guided shows plus the errors, the duration curves and the traces', async () => {
    get.mockResolvedValue({ data: payload })
    renderIt('expert')
    expect((await screen.findByTestId('time-base-score')).textContent).toBe('Fidelity 92 of 100 · Fair')
    const row = screen.getByRole('row', { name: /Peak net load/ })
    expect(row.textContent).toContain('27.0 MW')
    expect(row.textContent).toContain('17.0 MW')
    expect(row.textContent).toContain('-37.0 %')
    const nullRow = screen.getByRole('row', { name: /Renewable yield/ })
    expect(nullRow.textContent).toContain('—')
    expect(nullRow.textContent).toContain('so no error can be worked out')
    const dur = screen.getByTestId('time-base-duration')
    expect(dur.textContent).toContain('Full year (8,760 h)')
    expect(dur.textContent).toContain('Linked days (288 h)')
    expect(screen.getByTestId('time-base-traces-key').textContent).toBe('BestAverageWorst')
  })
})

describe('states', () => {
  it('shows nothing for a project without linked days', async () => {
    get.mockRejectedValue(refusal(409, { error_kind: NOT_LINKED_KIND, message: 'This project does not use linked representative days, so there is no time base to judge.' }))
    const { container } = renderIt('guided')
    await waitFor(() => expect(get).toHaveBeenCalled())
    await waitFor(() => expect(container.textContent).toBe(''))
  })

  it('shows nothing when the route answers 200 not_linked', async () => {
    get.mockResolvedValue({ data: { state: 'not_linked', error_kind: NOT_LINKED_KIND, message: 'No linked days.' } })
    const { container } = renderIt('guided')
    await waitFor(() => expect(get).toHaveBeenCalled())
    await waitFor(() => expect(container.textContent).toBe(''))
  })

  it('shows another 409 as the server worded it', async () => {
    get.mockRejectedValue(refusal(409, 'The year is not a whole calendar year: a month is missing days.'))
    renderIt('guided')
    expect(await screen.findByText(/a month is missing days/)).toBeTruthy()
    expect(screen.getByText('Not available for this run')).toBeTruthy()
  })

  it('reads the busy notice object', async () => {
    get.mockRejectedValue(refusal(409, { error_kind: 'network_busy', message: 'The model is being changed right now. Try again in a moment.' }))
    renderIt('guided')
    expect(await screen.findByText(/being changed right now/)).toBeTruthy()
  })

  it('says unavailable, never raw text, on another failure', async () => {
    get.mockRejectedValue(refusal(500, 'Traceback (most recent call last)'))
    renderIt('expert')
    expect(await screen.findByText('The time base could not be read. Try again in a moment.')).toBeTruthy()
    expect(screen.queryByText(/Traceback/)).toBeNull()
    expect(screen.getByText('Read failed')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('shows a busy loading region while it reads', () => {
    get.mockReturnValue(new Promise(() => {}))
    renderIt('guided')
    expect(screen.getByTestId('time-base-loading').getAttribute('aria-busy')).toBe('true')
  })
})
