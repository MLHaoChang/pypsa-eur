import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { QueueList, SolveJob, SolveJobStatus } from '../api/solveQueue'
import type { EhStudyPayload } from '../api/simulation'
import { useUIStore } from '../store/uiStore'
import { useRunOutcome } from './useRunOutcome'

const feed = vi.hoisted(() => ({
  queue: undefined as QueueList | undefined,
  study: null as EhStudyPayload | null,
}))

vi.mock('./useSolveQueue', () => ({ useSolveQueue: () => ({ data: feed.queue }) }))
vi.mock('../pages/hubDesign/useHubData', () => ({ useHubStudy: () => ({ study: feed.study }) }))

const start = 1_700_000_000

function job(id: string, status: SolveJobStatus, override: Partial<SolveJob> = {}): SolveJob {
  return {
    id, status, kind: 'solve', project_id: 'site-a', project_key: 'plant:site-a',
    position: null, objective: null, solve_time: null, condition: null, error: null,
    enqueued_at: start - 1, started_at: start, finished_at: status === 'running' ? null : start + 20,
    can_dismiss: false, started_by_me: true, ...override,
  }
}

function queue(...jobs: SolveJob[]) {
  feed.queue = {
    jobs,
    running: jobs.filter(row => row.status === 'running').map(row => row.id),
    paused: false,
  }
}

beforeEach(() => {
  feed.queue = undefined
  feed.study = null
  useUIStore.setState({ currentProject: 'site-a' })
})

describe('run outcomes', () => {
  it('ignores a run that ended before the tab saw it', () => {
    queue(job('before-open', 'completed'))
    feed.study = { status: 'done', started_at: start, finished_at: start + 30 }
    const { result } = renderHook(useRunOutcome)
    expect(result.current.outcome).toBeNull()
  })

  it('reports a seen running job when it ends, once even across refreshed records and dismissal', () => {
    queue(job('one', 'running'))
    const { result, rerender } = renderHook(useRunOutcome)
    expect(result.current.outcome).toBeNull()

    queue(job('one', 'completed'))
    rerender()
    const announced = result.current.outcome
    expect(announced).toMatchObject({ key: 'one', jobId: 'one', end: 'completed', seconds: 20 })

    queue(job('one', 'completed'))
    rerender()
    expect(result.current.outcome).toBe(announced)
    act(() => result.current.dismiss())
    expect(result.current.outcome).toBeNull()
    queue(job('one', 'completed'))
    rerender()
    expect(result.current.outcome).toBeNull()
  })

  it('never announces a run of another project even when seen running', () => {
    queue(job('foreign', 'running', { project_id: 'site-b', project_key: 'plant:site-b' }))
    const { result, rerender } = renderHook(useRunOutcome)
    queue(job('foreign', 'failed', { project_id: 'site-b', project_key: 'plant:site-b' }))
    rerender()
    expect(result.current.outcome).toBeNull()
  })

  it('clears the old line on a new run and reports its identical result as a different job', () => {
    const first = job('one', 'completed')
    const second = job('two', 'completed')
    queue(job('one', 'running'))
    const { result, rerender } = renderHook(useRunOutcome)
    queue(first)
    rerender()
    expect(result.current.outcome).toMatchObject({ end: 'completed', key: 'one', seconds: 20 })

    queue(first, job('two', 'running'))
    rerender()
    expect(result.current.outcome).toBeNull()
    queue(first, second)
    rerender()
    expect(result.current.outcome).toMatchObject({ end: 'completed', key: 'two', seconds: 20 })
  })

  it('clears the outcome on a project change and keeps it cleared when switching back', () => {
    queue(job('old', 'running'))
    const { result, rerender } = renderHook(useRunOutcome)
    queue(job('old', 'aborted'))
    rerender()
    expect(result.current.outcome).toMatchObject({ key: 'old', end: 'aborted' })

    act(() => useUIStore.setState({ currentProject: 'site-b' }))
    expect(result.current.outcome).toBeNull()
    act(() => useUIStore.setState({ currentProject: 'site-a' }))
    expect(result.current.outcome).toBeNull()
  })

  it('tracks a study alongside a calculation and announces the last to finish', () => {
    const studyStart = start + 1
    queue(job('optimise', 'running'))
    feed.study = { status: 'running', started_at: studyStart }
    const { result, rerender } = renderHook(useRunOutcome)

    queue(job('optimise', 'completed'))
    rerender()
    expect(result.current.outcome).toBeNull()

    feed.study = { status: 'done', started_at: studyStart, finished_at: start + 30 }
    rerender()
    expect(result.current.outcome).toMatchObject({
      key: `study:${studyStart}`, jobId: null, end: 'completed', seconds: 29,
    })
  })

  it('chooses the latest end across multiple queue jobs and the study', () => {
    queue(job('first', 'running'), job('second', 'running'))
    feed.study = { status: 'running', started_at: start }
    const { result, rerender } = renderHook(useRunOutcome)

    queue(job('first', 'completed', { finished_at: start + 30 }), job('second', 'completed'))
    feed.study = { status: 'done', started_at: start, finished_at: start + 25 }
    rerender()
    expect(result.current.outcome).toMatchObject({ key: 'first', end: 'completed' })
  })

  it.each([false, true])('keeps the line clear when an active job disappears (queue unavailable: %s)', unavailable => {
    const first = job('first', 'completed', { finished_at: start + 30 })
    queue(job('first', 'running'), job('second', 'running'))
    const { result, rerender } = renderHook(useRunOutcome)
    queue(first, job('second', 'running'))
    rerender()
    expect(result.current.outcome).toBeNull()

    if (unavailable) feed.queue = undefined
    else queue(first)
    rerender()
    expect(result.current.outcome).toBeNull()

    if (unavailable) {
      queue(first, job('second', 'completed'))
      rerender()
      expect(result.current.outcome).toMatchObject({ key: 'first', end: 'completed' })
    }
  })

  it('keeps the line clear when a running study disappears without completing', () => {
    queue(job('optimise', 'running'))
    feed.study = { status: 'running', started_at: start }
    const { result, rerender } = renderHook(useRunOutcome)
    queue(job('optimise', 'completed'))
    rerender()
    expect(result.current.outcome).toBeNull()

    feed.study = null
    rerender()
    expect(result.current.outcome).toBeNull()
  })

  it.each([
    ['newer calculation arrives first', true, start + 14.875, start + 3.5, 'optimise'],
    ['newer study arrives first', false, start + 3.5, start + 14.875, `study:${start}`],
    ['older calculation arrives first', true, start + 3.5, start + 14.875, `study:${start}`],
    ['older study arrives first', false, start + 14.875, start + 3.5, 'optimise'],
    ['equal study time arrives first', false, start + 14.875, start + 14.875, `study:${start}`],
    ['missing study time arrives first', false, start + 14.875, undefined, `study:${start}`],
  ] as const)('keeps the same last run across separate responses: %s', (_case, queueFirst, jobEnd, studyEnd, key) => {
    queue(job('optimise', 'running'))
    feed.study = { status: 'running', started_at: start }
    const { result, rerender } = renderHook(useRunOutcome)
    const finishQueue = () => queue(job('optimise', 'completed', { finished_at: jobEnd }))
    const finishStudy = () => { feed.study = { status: 'done', started_at: start, finished_at: studyEnd } }
    const responses = queueFirst ? [finishQueue, finishStudy] : [finishStudy, finishQueue]

    responses[0]()
    rerender()
    expect(result.current.outcome).toBeNull()
    responses[1]()
    rerender()
    expect(result.current.outcome).toMatchObject({ key, end: 'completed' })
  })

  it.each([
    ['calculation ends later', start + 30, start + 20, 'optimise'],
    ['study ends later', start + 20, start + 30, `study:${start}`],
    ['same finish time', start + 20, start + 20, `study:${start}`],
    ['calculation time missing', null, start + 20, `study:${start}`],
    ['study time missing', start + 20, undefined, `study:${start}`],
    ['study time unreadable', start + 20, 'unreadable', `study:${start}`],
    ['study time includes a zone offset', start + 30, '2023-11-15T00:13:40+02:00', 'optimise'],
  ])('reports the right outcome when both end before the next read: %s', (_case, jobEnd, studyEnd, key) => {
    queue(job('optimise', 'running'))
    feed.study = { status: 'running', started_at: start }
    const { result, rerender } = renderHook(useRunOutcome)

    queue(job('optimise', 'completed', { finished_at: jobEnd }))
    feed.study = { status: 'done', started_at: start, finished_at: studyEnd as number | undefined }
    rerender()
    expect(result.current.outcome).toMatchObject({ key, end: 'completed' })
  })
})
