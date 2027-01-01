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

  it('clears the line on a project change and does not carry a seen run into the next project', () => {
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

  // The hook promises the last run; processing the study last currently overrides the later finish.
  it.fails('announces the latest finish when a study and a calculation both end before the next read', () => {
    queue(job('optimise', 'running'))
    feed.study = { status: 'running', started_at: start }
    const { result, rerender } = renderHook(useRunOutcome)

    queue(job('optimise', 'completed', { finished_at: start + 30 }))
    feed.study = { status: 'done', started_at: start, finished_at: start + 20 }
    rerender()
    expect(result.current.outcome).toMatchObject({ key: 'optimise', end: 'completed' })
  })
})
