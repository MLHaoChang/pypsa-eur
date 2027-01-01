import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ReportJobRecord } from '../../api/reports'
import { formatElapsed, ReportJobStrip, sectionTitle } from './ReportJobStrip'

const start = 1_700_000_000

function record(override: Partial<ReportJobRecord> = {}): ReportJobRecord {
  return {
    report_id: 'report-1', status: 'running', version: null, mode: 'generate', section: null,
    progress: { done: 1, total: 3, current: 'cost' }, repairs: 0, prose_failures: [],
    error: null, started_at: start, finished_at: null, profile_id: 'local-writer', model: 'test-model',
    ...override,
  }
}

afterEach(() => vi.useRealTimers())

describe('report strip formatting', () => {
  it.each([
    [0, '0:00'], [59, '0:59'], [60, '1:00'], [3600, '60:00'], [-1, '0:00'],
  ])('formats %s elapsed seconds as %s, clamping a clock behind the start', (seconds, display) => {
    expect(formatElapsed(seconds)).toBe(display)
  })

  it('looks up section names in the report, then the catalogue, then uses an unknown id', () => {
    expect(sectionTitle('cost', { cost: 'Current report costs' })).toBe('Current report costs')
    expect(sectionTitle('cost')).toBe('Cost at target')
    expect(sectionTitle('customer-notes')).toBe('customer-notes')
    expect(sectionTitle(null)).toBe('')
  })
})

describe('report jobs', () => {
  it('shows a running job with its current section, progress and a ticking nonnegative clock', () => {
    vi.useFakeTimers()
    vi.setSystemTime((start - 1) * 1000)
    render(<ReportJobStrip record={record()} progressPct={33} titles={{ cost: 'Current report costs' }} />)
    expect(screen.getByText('Writing the report')).toBeDefined()
    expect(screen.getByText('1/3')).toBeDefined()
    expect(screen.getByTestId('report-job-current').textContent).toBe('Current report costs')
    expect(screen.getByRole('progressbar', { name: 'Report generation progress' })
      .getAttribute('aria-valuenow')).toBe('33')
    expect(screen.getByTestId('report-job-elapsed').textContent).toBe('0:00 elapsed')

    act(() => { vi.advanceTimersByTime(2000) })
    expect(screen.getByTestId('report-job-elapsed').textContent).toBe('0:01 elapsed')
  })

  it('freezes a finished job at the recorded duration and releases the clock timer', () => {
    vi.useFakeTimers()
    vi.setSystemTime((start + 56) * 1000)
    const { rerender } = render(<ReportJobStrip record={record()} progressPct={33} />)
    expect(vi.getTimerCount()).toBe(1)
    const completed = record({ status: 'done', version: 4, finished_at: start + 59, repairs: 2 })
    rerender(<ReportJobStrip record={completed} progressPct={null} />)
    expect(screen.getByTestId('report-job-done').textContent)
      .toContain('Report written v4 by local-writer · test-model · 1/3 sections · 2 repairs · 0:59')
    expect(vi.getTimerCount()).toBe(0)

    act(() => { vi.advanceTimersByTime(5000) })
    expect(screen.getByTestId('report-job-done').textContent).toContain('0:59')
    expect(screen.queryByRole('progressbar')).toBeNull()
  })

  it('shows a failed job with the server reason and no running controls', () => {
    const failed = record({ status: 'failed', finished_at: start + 60, error: 'Model timed out' })
    render(<ReportJobStrip record={failed} progressPct={null} onAbort={vi.fn()} />)
    expect(screen.getByRole('alert').textContent).toContain('Generation failed — Model timed out (1:00)')
    expect(screen.queryByRole('button', { name: 'Abort' })).toBeNull()
  })

  it('offers Abort once, stays stopping across running updates, and marks the stopped report partial', () => {
    const stop = vi.fn()
    const { rerender } = render(<ReportJobStrip record={record()} progressPct={33} onAbort={stop} />)
    fireEvent.click(screen.getByRole('button', { name: 'Abort' }))
    expect(stop).toHaveBeenCalledTimes(1)

    const running = record({ progress: { done: 2, total: 3, current: 'sizing' } })
    rerender(<ReportJobStrip record={running} progressPct={67} onAbort={stop} aborting />)
    const stopping = screen.getByRole<HTMLButtonElement>('button', { name: 'stopping…' })
    expect(stopping.disabled).toBe(true)
    fireEvent.click(stopping)
    expect(stop).toHaveBeenCalledTimes(1)

    const stopped = { ...running, status: 'aborted', finished_at: start + 61 } as const
    rerender(<ReportJobStrip record={stopped} progressPct={null} onAbort={stop} aborting />)
    expect(screen.queryByRole('button', { name: 'stopping…' })).toBeNull()
    expect(screen.getByTestId('report-job-done').textContent)
      .toContain('Stopped (partial — the sections not reached are stated as not established)')
  })

  it('names every failed section with its own reason and falls back to an unknown section id', () => {
    const partial = record({
      status: 'done', finished_at: start + 60, prose_failures: [
        { section_id: 'executive_summary', reason: 'No summary profile', repairs: 0 },
        { section_id: 'cost', reason: 'Invalid JSON', repairs: 2 },
        { section_id: 'customer-notes', reason: 'Provider unavailable', repairs: 0 },
      ],
    })
    render(<ReportJobStrip record={partial} progressPct={null} titles={{ cost: 'Project costs' }} />)
    const failures = screen.getByRole('list', { name: 'Sections the model could not write' })
    expect(within(failures).getAllByRole('listitem').map(row => row.textContent)).toEqual([
      'Executive summary — No summary profile',
      'Project costs — Invalid JSON after 2 repairs',
      'customer-notes — Provider unavailable',
    ])
  })
})
