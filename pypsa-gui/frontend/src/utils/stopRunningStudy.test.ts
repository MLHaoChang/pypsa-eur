// template-e2e 59 item 3: a switch or delete stops ANY running study, not only
// the Guided one. `stopRunningStudy` asks `GET /results/running_study`, aborts
// each live study through the backend's own table, and polls until none runs,
// bounded at 60 s.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import fixture from '../test/fixtures/studyAbortTable.generated.json'

const getRunningStudy = vi.fn()
const abortStudyAt = vi.fn()
vi.mock('../api/simulation', () => ({
  simulationApi: {},
  resultsApi: {
    getRunningStudy: (...a: unknown[]) => getRunningStudy(...a),
    abortStudyAt: (...a: unknown[]) => abortStudyAt(...a),
  },
}))
const loading = vi.fn()
const dismiss = vi.fn()
vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), {
    loading: (...a: unknown[]) => loading(...a),
    dismiss: (...a: unknown[]) => dismiss(...a),
    error: vi.fn(), success: vi.fn(),
  }),
}))

const { stopRunningStudy } = await import('./projectActions')
const { STUDY_ABORT_TABLE, studyAbortPath } = await import('./studyAbortTable')
const { useUIStore } = await import('../store/uiStore')

const PROJECT = { id: null, name: 'Alpha' }
const IDLE = { study: null, label: null, aborting: false, kind: null, study_id: null, running: [], project: PROJECT }
const row = (study: string, extra: Partial<{ aborting: boolean; kind: string | null; study_id: string | null }> = {}) => ({
  study, label: STUDY_ABORT_TABLE.studies.find(s => s.key === study)!.label,
  aborting: false, kind: null, study_id: null, ...extra,
})
const probe = (...rows: ReturnType<typeof row>[]) =>
  rows.length ? { ...rows[0], running: rows, project: PROJECT } : IDLE

beforeEach(() => {
  getRunningStudy.mockReset(); abortStudyAt.mockReset(); loading.mockReset(); dismiss.mockReset()
  abortStudyAt.mockResolvedValue({ status: 'running', aborting: true })
  useUIStore.setState({ currentProject: 'Alpha' })
})
afterEach(() => { vi.useRealTimers() })

describe('the abort table (GK B T1)', () => {
  it('equals the table the backend emits, exactly', () => {
    expect(STUDY_ABORT_TABLE).toEqual(fixture)
  })
})

describe('stopRunningStudy', () => {
  it('idle: returns ok and aborts nothing', async () => {
    getRunningStudy.mockResolvedValue(IDLE)
    await expect(stopRunningStudy('switching')).resolves.toEqual({ ok: true })
    expect(abortStudyAt).not.toHaveBeenCalled()
    expect(loading).not.toHaveBeenCalled()
  })

  const expected: Record<string, string> = {
    fmea_sweep: '/results/fmea_sweep/abort',
    frontier: '/results/frontier/abort',
    mc: '/results/mc/abort',
    coupling_loop: '/results/coupling_loop/abort',
    margin_loop: '/results/margin_loop/abort',
    eh_study: '/results/eh_study/abort',
    investment_case: '/results/investment_case/abort',
    business_case: '/results/business_case/abort',
    decision_study: '/projects/Alpha/studies/s%201/run/abort',
    report_job: '/projects/Alpha/reports/generate/abort',
    front: '/results/front/abort',
  }

  it('has an expected path for every key in the table', () => {
    expect(Object.keys(expected).sort()).toEqual(STUDY_ABORT_TABLE.studies.map(s => s.key).sort())
  })

  for (const [key, path] of Object.entries(expected)) {
    it(`${key}: calls its own abort path, then waits until it stops`, async () => {
      const r = row(key, key === 'decision_study' ? { kind: 'run', study_id: 's 1' } : {})
      getRunningStudy.mockResolvedValueOnce(probe(r)).mockResolvedValueOnce(probe({ ...r, aborting: true }))
        .mockResolvedValue(IDLE)
      vi.useFakeTimers()
      const out = stopRunningStudy('deleting')
      await vi.advanceTimersByTimeAsync(2_000)
      await expect(out).resolves.toEqual({ ok: true })
      expect(abortStudyAt).toHaveBeenCalledTimes(1)
      expect(abortStudyAt).toHaveBeenCalledWith(path)
    })
  }

  it.each([
    ['tornado', '/projects/Alpha/studies/s1/findings/tornado/abort'],
    ['supply_architectures', '/projects/Alpha/studies/s1/supply-architectures/abort'],
    ['system_type_map', '/projects/Alpha/studies/s1/system-type-map/abort'],
  ])('a decision study of kind %s uses that kind\'s abort', (kind, path) => {
    expect(studyAbortPath({ study: 'decision_study', kind, study_id: 's1' }, 'Alpha')).toBe(path)
  })

  it('shows the loading toast with the label, never the key', async () => {
    getRunningStudy.mockResolvedValueOnce(probe(row('margin_loop'))).mockResolvedValue(IDLE)
    vi.useFakeTimers()
    const out = stopRunningStudy('deleting')
    await vi.advanceTimersByTimeAsync(1_000)
    await out
    expect(loading).toHaveBeenCalledWith('Stopping a margin-loop study before deleting…', expect.anything())
    expect(dismiss).toHaveBeenCalled()
  })

  it('stops every live study, not only the first', async () => {
    getRunningStudy.mockResolvedValueOnce(probe(row('margin_loop'), row('report_job'))).mockResolvedValue(IDLE)
    vi.useFakeTimers()
    const out = stopRunningStudy('switching')
    await vi.advanceTimersByTimeAsync(1_000)
    await expect(out).resolves.toEqual({ ok: true })
    expect(abortStudyAt.mock.calls.map(c => c[0])).toEqual([
      '/results/margin_loop/abort', '/projects/Alpha/reports/generate/abort'])
  })

  it('aborting on entry: waits for it, with no second abort', async () => {
    const r = row('margin_loop', { aborting: true })
    getRunningStudy.mockResolvedValueOnce(probe(r)).mockResolvedValueOnce(probe(r)).mockResolvedValue(IDLE)
    vi.useFakeTimers()
    const out = stopRunningStudy('switching')
    await vi.advanceTimersByTimeAsync(2_000)
    await expect(out).resolves.toEqual({ ok: true })
    expect(abortStudyAt).not.toHaveBeenCalled()
    expect(getRunningStudy).toHaveBeenCalledTimes(3)
  })

  it('an abort that fails and a study that never stops: refuses after 60 s with the label', async () => {
    getRunningStudy.mockResolvedValue(probe(row('margin_loop')))
    abortStudyAt.mockRejectedValue(new Error('Request failed with status code 500'))
    vi.useFakeTimers()
    const out = stopRunningStudy('deleting')
    let settled = false
    void out.then(() => { settled = true })
    await vi.advanceTimersByTimeAsync(59_000)
    expect(settled).toBe(false)
    await vi.advanceTimersByTimeAsync(2_000)
    await expect(out).resolves.toEqual({
      ok: false, label: 'a margin-loop study',
      message: 'A margin-loop study is still stopping. Try again in a moment.',
    })
    expect(abortStudyAt).toHaveBeenCalledTimes(1)
  })

  it('a later probe failure refuses as still stopping, and raw axios text never shows', async () => {
    getRunningStudy.mockResolvedValueOnce(probe(row('frontier')))
      .mockRejectedValue(new Error('Network Error'))
    vi.useFakeTimers()
    const out = stopRunningStudy('switching')
    await vi.advanceTimersByTimeAsync(1_000)
    const r = await out
    expect(r).toEqual({ ok: false, label: 'a frontier study',
      message: 'A frontier study is still stopping. Try again in a moment.' })
  })
})

describe('stopRunningStudy, review fixes', () => {
  it('a failed FIRST probe says it could not check, not that anything is stopping', async () => {
    getRunningStudy.mockRejectedValue(new Error('Network Error'))
    await expect(stopRunningStudy('deleting')).resolves.toEqual({ ok: false, label: 'the study',
      message: 'Could not check whether a study is running. Try again in a moment.' })
    expect(abortStudyAt).not.toHaveBeenCalled()
  })

  it('a key that leaves the running list and starts again is aborted again', async () => {
    const m = row('margin_loop'), rep = row('report_job')
    getRunningStudy
      .mockResolvedValueOnce(probe(m, rep))
      .mockResolvedValueOnce(probe({ ...rep, aborting: true }))
      .mockResolvedValueOnce(probe(m, { ...rep, aborting: true }))
      .mockResolvedValue(IDLE)
    vi.useFakeTimers()
    const out = stopRunningStudy('switching')
    await vi.advanceTimersByTimeAsync(3_000)
    await expect(out).resolves.toEqual({ ok: true })
    expect(abortStudyAt.mock.calls.map(c => c[0])).toEqual([
      '/results/margin_loop/abort', '/projects/Alpha/reports/generate/abort', '/results/margin_loop/abort'])
  })

  it('the 60 s budget is checked before each abort POST, not only in the poll', async () => {
    getRunningStudy.mockResolvedValue(probe(row('margin_loop'), row('report_job')))
    abortStudyAt.mockImplementationOnce(() => new Promise(r => setTimeout(() => r({}), 61_000)))
    vi.useFakeTimers()
    const out = stopRunningStudy('deleting')
    await vi.advanceTimersByTimeAsync(62_000)
    await expect(out).resolves.toMatchObject({ ok: false, label: 'a margin-loop study' })
    expect(abortStudyAt).toHaveBeenCalledTimes(1)
  })

  it("fills {name} from the backend's project, not the tab's", async () => {
    useUIStore.setState({ currentProject: 'Alpha' })
    const r = row('report_job')
    getRunningStudy.mockResolvedValueOnce({ ...r, running: [r], project: { id: 'uuid-b', name: 'Beta' } })
      .mockResolvedValue(IDLE)
    vi.useFakeTimers()
    const out = stopRunningStudy('switching')
    await vi.advanceTimersByTimeAsync(1_000)
    await out
    expect(abortStudyAt).toHaveBeenCalledWith('/projects/uuid-b/reports/generate/abort')
  })
})
