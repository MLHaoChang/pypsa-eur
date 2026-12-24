import { describe, expect, it } from 'vitest'
import { activeJobForProject } from './useSolveQueue'
import type { QueueList, SolveJob } from '../api/solveQueue'

const job = (id: string, kind: SolveJob['kind']) => ({ id, kind, project_id: 'p', status: 'running' }) as SolveJob

describe('activeJobForProject', () => {
  it('passes over an integrated design, which runs beside the project’s own runs', () => {
    const list = { jobs: [job('design', 'integrated_design'), job('solve', 'solve')] } as QueueList
    expect(activeJobForProject(list, 'p')?.id).toBe('solve')
    expect(activeJobForProject({ ...list, jobs: list.jobs.slice(0, 1) }, 'p')).toBeUndefined()
  })
})
