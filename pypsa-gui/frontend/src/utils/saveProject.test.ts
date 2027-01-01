// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SaveResult } from '../api/types'
import { useUIStore } from '../store/uiStore'

const calls: string[] = []
vi.mock('./pendingEdgeDeletes', () => ({
  flushPendingEdgeDeletes: vi.fn(async () => { calls.push('edges'); return { flushed: 0, failed: 0 } }),
}))
vi.mock('../pages/TopologyCanvas', () => ({
  flushPendingLayoutToServer: vi.fn(async (name: string) => { calls.push(`diagram ${name}`); return { status: 'server', nodes: 2, edges: 1 } }),
}))
vi.mock('../site3d/sitesStore', () => ({
  flushPendingSitesToServer: vi.fn(async (name: string, o: { previousProject: string | null }) => { calls.push(`sites ${name} from ${o.previousProject}`); return { status: 'none' } }),
}))
vi.mock('../pages/mapLayoutStore', () => ({
  flushPendingMapLayoutToServer: vi.fn(async (name: string, o: { previousProject: string | null }) => { calls.push(`map ${name} from ${o.previousProject}`); return { status: 'none' } }),
}))
import { flushPendingLayoutToServer } from '../pages/TopologyCanvas'
import { flushPendingEdgeDeletes } from './pendingEdgeDeletes'
import { persistProject, raiseOtherProject, readSaveRefusal, useSaveActivity } from './saveProject'

const answer = (status: number, detail: unknown) => ({ response: { status, data: { detail } } })
const saved = (name: string) => ({ saved: name, bus_count: 1 }) as SaveResult
const RESULTS = answer(409, { error_kind: 'stored_results_replaced', message: 'Two tables go.', results: ['a', 'b'] })
const OTHER = answer(409, "The server is bound to project 'other', not 'demo'.")

beforeEach(() => {
  calls.length = 0
  useSaveActivity.setState({ saving: [], refused: null, autosaves: false })
  useUIStore.setState({ currentProject: 'demo', projectMismatch: null, saveHeldForResults: false })
})

describe('readSaveRefusal', () => {
  it('names each refusal, with the sentence of the server', () => {
    expect(readSaveRefusal(RESULTS, 'demo')).toMatchObject({ kind: 'results', question: { name: 'demo', results: ['a', 'b'] }, sentence: 'Two tables go.' })
    expect(readSaveRefusal(OTHER, 'demo')).toMatchObject({ kind: 'otherProject', tab: 'demo', backend: 'other' })
    expect(readSaveRefusal(answer(409, { error_kind: 'project_locked', message: 'Ada is editing.' }), 'demo')).toEqual({ kind: 'refused', sentence: 'Ada is editing.' })
    expect(readSaveRefusal(answer(409, 'Network is empty.'), 'demo')).toEqual({ kind: 'empty', sentence: 'Network is empty.' })
    expect(readSaveRefusal(answer(500, 'Disk full.'), 'demo')).toEqual({ kind: 'failed', sentence: 'Disk full.' })
  })

  it('tells no answer from an error of the page itself', () => {
    expect(readSaveRefusal({ request: {} }, 'demo').kind).toBe('interrupted')
    expect(readSaveRefusal(new Error('x'), 'demo').kind).toBe('failed')
  })
})

describe('raiseOtherProject', () => {
  it('raises the mismatch for the open project only', () => {
    raiseOtherProject(readSaveRefusal(OTHER, 'demo'))
    expect(useUIStore.getState().projectMismatch).toEqual({ tab: 'demo', backend: 'other' })
    useUIStore.setState({ projectMismatch: null, currentProject: 'third' })
    raiseOtherProject(readSaveRefusal(OTHER, 'demo'))
    expect(useUIStore.getState().projectMismatch).toBeNull()
  })
})

describe('persistProject', () => {
  it('commits waiting deletes, saves the network, then what stands beside it', async () => {
    const r = await persistProject('demo', async expected => { calls.push(`network ${expected}`); return saved('demo') })
    expect(calls).toEqual(['edges', 'network demo', 'diagram demo', 'sites demo from demo', 'map demo from demo'])
    expect(r.layoutHint).toBe(' · layout: 2n/1e')
  })

  it('asserts no name when it saves under another one, and re-homes what waited for the old one', async () => {
    await persistProject('copy', async expected => { calls.push(`network ${expected}`); return saved('copy') })
    expect(calls.slice(1)).toEqual(['network undefined', 'diagram copy', 'sites copy from demo', 'map copy from demo'])
  })

  it('still asserts the old name when the project is switched while deletes are committed', async () => {
    vi.mocked(flushPendingEdgeDeletes).mockImplementationOnce(async () => { useUIStore.setState({ currentProject: 'other' }); return { flushed: 1, failed: 0 } })
    const send = vi.fn(async () => saved('demo'))
    await persistProject('demo', send)
    expect(send).toHaveBeenCalledWith('demo')
  })

  it('tells that a save is under way, and no longer', async () => {
    let done = (_: SaveResult) => {}
    const p = persistProject('demo', () => new Promise(resolve => { done = resolve }))
    expect(useSaveActivity.getState().saving).toEqual(['demo'])
    await vi.waitFor(() => expect(calls).toEqual(['edges']))
    await Promise.resolve()
    done(saved('demo'))
    await p
    expect(useSaveActivity.getState().saving).toEqual([])
  })

  it('writes nothing beside a refused save, keeps the refusal and throws', async () => {
    await expect(persistProject('demo', () => Promise.reject(RESULTS))).rejects.toBe(RESULTS)
    expect(calls).toEqual(['edges'])
    expect(useUIStore.getState().saveHeldForResults).toBe(true)
    expect(useSaveActivity.getState()).toMatchObject({ saving: [], refused: { project: 'demo', refusal: { kind: 'results' } } })
  })

  it('forgets the refusal at the next save of that project, not of another', async () => {
    await persistProject('demo', () => Promise.reject(OTHER)).catch(() => {})
    await persistProject('third', async () => saved('third'), 'third')
    expect(useSaveActivity.getState().refused?.project).toBe('demo')
    await persistProject('demo', async () => saved('demo'))
    expect(useSaveActivity.getState().refused).toBeNull()
  })

  it('tells of the first save of a network without a name', async () => {
    useUIStore.setState({ currentProject: null })
    const p = persistProject('first', () => Promise.reject(OTHER))
    expect(useSaveActivity.getState().saving).toEqual([null])
    await p.catch(() => {})
    expect(useSaveActivity.getState()).toMatchObject({ saving: [], refused: { project: null } })
  })

  it('shows a refused copy on the project it was made from', async () => {
    await persistProject('copy', () => Promise.reject(OTHER)).catch(() => {})
    expect(useSaveActivity.getState().refused?.project).toBe('demo')
  })

  it('does not fail the save when the diagram cannot be written, and says so', async () => {
    vi.mocked(flushPendingLayoutToServer).mockRejectedValueOnce(new Error('no'))
    const r = await persistProject('demo', async () => saved('demo'))
    expect(r.layoutHint).toContain('layout flush failed')
    expect(calls).toContain('map demo from demo')
  })
})
