// project-viewer-role 07 + 08: the failed-run banner for `project_view_only`
// and the "Run again" control for a viewer.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { DecisionStudy, RunRecord } from '../../api/decisionStudies'
import { DRAFT_REFUSAL_WORDS, runErrorKind } from '../../components/runMonitor/runWords'
import { useUIStore } from '../../store/uiStore'
import RunStep from './RunStep'

const study = { intake: {} } as unknown as DecisionStudy
const failed = (error: string): RunRecord => ({
  status: 'failed', study_id: 's', fidelity: 'quick_screen', options: [], solved: [], current: null,
  pending: [], solves_charged: 0, campaign: null, error, started_at: 0, finished_at: 1,
} as RunRecord)

const show = (run: RunRecord | null) =>
  render(<RunStep study={study} run={run} error={null} onStart={vi.fn()} onAbort={vi.fn()} busy={false} />)

afterEach(() => { cleanup(); useUIStore.getState().setProjectAccess({ my_access: 'edit' }) })

describe('failed-run banner', () => {
  it('names the owner for project_view_only, with the existing words, and does not invite a re-run', () => {
    show(failed('project_view_only: You can view this project. Ask its owner for edit access.'))
    const note = screen.getByTestId('run-failed-view-only')
    expect(note.textContent).toBe(DRAFT_REFUSAL_WORDS.project_view_only)
    expect(note.textContent).toContain('ask the project owner for edit access')
    expect(screen.queryByText(/then run again/)).toBeNull()
  })

  it('keeps today\'s advice for every other failure', () => {
    show(failed('RuntimeError: solver crashed'))
    expect(screen.getByText('RuntimeError: solver crashed')).toBeTruthy()
    expect(screen.getByText('Check your answers and assumptions, then run again.')).toBeTruthy()
    expect(screen.queryByTestId('run-failed-view-only')).toBeNull()
  })

  it('reads the kind off the front of the error', () => {
    expect(runErrorKind('project_view_only: x')).toBe('project_view_only')
    expect(runErrorKind('RuntimeError: x')).toBeNull() // not a snake_case kind
    expect(runErrorKind(null)).toBeNull()
  })
})

describe('Run again for a viewer', () => {
  it('is disabled with the view-only reason', () => {
    useUIStore.getState().setProjectAccess({ my_access: 'view' })
    show(failed('x: y'))
    const btn = screen.getByRole('button', { name: 'Run again' }) as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    expect(btn.title).toContain('Ask its owner for edit access')
  })

  it('stays enabled for an editor', () => {
    show(failed('x: y'))
    expect((screen.getByRole('button', { name: 'Run again' }) as HTMLButtonElement).disabled).toBe(false)
  })
})
