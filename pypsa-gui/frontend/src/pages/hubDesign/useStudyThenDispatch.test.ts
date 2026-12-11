import { renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '../../store/uiStore'
import { studyJustFinished, useStudyThenDispatch } from './useStudyThenDispatch'

const running = { status: 'running', started_at: 100 }
const done = { status: 'done', started_at: 100 }

describe('studyJustFinished', () => {
  it('is true only for the same run, seen running, now done', () => {
    expect(studyJustFinished(running, done)).toBe(true)
    expect(studyJustFinished(done, done)).toBe(false)
    expect(studyJustFinished(null, done)).toBe(false)
    expect(studyJustFinished(running, { status: 'failed', started_at: 100 })).toBe(false)
    expect(studyJustFinished(running, { status: 'aborted', started_at: 100 })).toBe(false)
    expect(studyJustFinished(running, { status: 'done', started_at: 200 })).toBe(false)
    expect(studyJustFinished({ status: 'running' }, { status: 'done' })).toBe(false)
  })
})

describe('useStudyThenDispatch', () => {
  const requestDispatchSolve = vi.fn()
  const requestRunSolve = vi.fn()
  beforeEach(() => {
    requestDispatchSolve.mockReset()
    requestRunSolve.mockReset()
    useUIStore.setState({ requestDispatchSolve, requestRunSolve })
  })

  type Props = { study: typeof running | null; project: string | null }
  const mount = (initial: Props) =>
    renderHook((p: Props) => useStudyThenDispatch(p.study, p.project), { initialProps: initial })

  it('queues the dispatch solve once when the watched study finishes', () => {
    const h = mount({ study: running, project: 'A' })
    expect(requestDispatchSolve).not.toHaveBeenCalled()
    h.rerender({ study: done, project: 'A' })
    expect(requestDispatchSolve).toHaveBeenCalledTimes(1)
    expect(requestRunSolve).not.toHaveBeenCalled()
    h.rerender({ study: { ...done }, project: 'A' })
    expect(requestDispatchSolve).toHaveBeenCalledTimes(1)
  })

  it('does nothing for a study already done on mount, or one that failed', () => {
    const h = mount({ study: done, project: 'A' })
    h.rerender({ study: { ...done }, project: 'A' })
    h.rerender({ study: { status: 'running', started_at: 300 }, project: 'A' })
    h.rerender({ study: { status: 'failed', started_at: 300 }, project: 'A' })
    expect(requestDispatchSolve).not.toHaveBeenCalled()
  })

  it('does nothing when the project changed between the two reads', () => {
    const h = mount({ study: running, project: 'A' })
    h.rerender({ study: done, project: 'B' })
    expect(requestDispatchSolve).not.toHaveBeenCalled()
  })
})
