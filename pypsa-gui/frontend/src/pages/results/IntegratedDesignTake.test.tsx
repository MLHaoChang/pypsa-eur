// “Use this design”: the question shows the backend's own list (`__fixtures__/integratedDesignTake.json`, held to it by
// `backend/tests/test_integrated_design_take.py`), and only that list goes in.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import designs from './__fixtures__/integratedDesign.json'
import lists from './__fixtures__/integratedDesignTake.json'
import type { IntegratedDesign } from '../../api/integratedDesign'
import { useUIStore } from '../../store/uiStore'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('../../api/client', async original => ({ ...await original<object>(), default: http }))
const actions = vi.hoisted(() => ({ saveProjectQuietly: vi.fn(async (_: string) => true), invalidateNetworkQueries: vi.fn() }))
vi.mock('../../utils/projectActions', () => actions)

import IntegratedDesignTab, { IntegratedDesignLine } from './IntegratedDesignTab'
import { USE_DESIGN, USE_FAILED, USE_LIST_FAILED, USE_NOT_SAVED, USE_NOT_YET, USE_READ_ONLY } from './IntegratedDesignTake'

const URL = '/projects/My%20site/integrated-design'
const examples = designs as unknown as Record<string, IntegratedDesign>
const current = Object.values(examples).find(d => d.state === 'current')!
const old = examples.out_of_date
const IDLE = { state: 'idle', steps: [], sets_done: null, sets: null, job_id: null, reason: null, ended_in: null, ended_at: null, started_at: null }

/** What the server holds. */
let design: IntegratedDesign
let list: object
let run: object
const refused = (status: number, message: string) => ({ response: { status, data: { detail: { error_kind: 'x', message } } } })
const show = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  // As the app does after an edit: everything of the project is read again.
  actions.invalidateNetworkQueries.mockImplementation(() => void qc.invalidateQueries())
  render(<QueryClientProvider client={qc}><IntegratedDesignTab /></QueryClientProvider>)
  return () => void qc.invalidateQueries()
}
const button = () => screen.getByRole('button', { name: USE_DESIGN }) as HTMLButtonElement
const ask = async () => { fireEvent.click(await screen.findByRole('button', { name: USE_DESIGN })); return within(await screen.findByRole('dialog')) }
const lastOf = (d: ReturnType<typeof within>) => d.getByRole('button', { name: USE_DESIGN }) as HTMLButtonElement

beforeEach(() => {
  vi.clearAllMocks()
  actions.saveProjectQuietly.mockResolvedValue(true)
  useUIStore.setState({ currentProject: 'My site', uiMode: 'guided', readOnly: false, lastSavedByProject: {} })
  design = current; list = lists.eh_datacenter; run = IDLE
  http.get.mockImplementation(async (url: string) => ({
    data: url === URL ? design : url === `${URL}/take` ? list : url === `${URL}/run` ? run : {},
  }))
  http.post.mockImplementation(async () => {
    design = { ...old, text: 'The units of this design are in the project now.', taken_at: '2026-12-24T10:00:00+00:00' }
    return { data: { taken: true, units: [] } }
  })
})
afterEach(cleanup)

describe('TakeDesign', () => {
  it.each(Object.keys(lists))('shows the whole list before anything changes: %s', async tid => {
    const of = lists[tid as keyof typeof lists]
    list = of
    show()
    const d = await ask()
    await d.findByText(of.headline)
    const text = screen.getByRole('dialog').textContent ?? ''
    for (const r of of.adds.rows) for (const x of [r.name, String(r.units), r.size, r.together, r.year, r.price]) expect(text).toContain(x)
    for (const x of [...of.holds.rows, ...of.notes, ...current.answer!.marks.map(m => m.text)]) expect(text).toContain(x)
    // A year only where the site is built in steps.
    expect(text.includes('Bought in')).toBe(of.adds.rows.some(r => r.year !== ''))
    expect(text).not.toMatch(/undefined|null|NaN|\[object/)
    expect(document.activeElement).toBe(d.getByRole('button', { name: 'Cancel' }))
    fireEvent.click(d.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(http.post).not.toHaveBeenCalled()
  })

  it('says when the design costs more than the budget', async () => {
    list = { ...lists.eh_datacenter, budget: 'The design costs more than the project’s budget.' }
    show()
    await (await ask()).findByText('The design costs more than the project’s budget.')
  })

  it('puts in exactly the list that was shown, saves the project, and says that it is in', async () => {
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    fireEvent.click(lastOf(d))
    await screen.findByTestId('design-taken')
    expect(http.post.mock.calls.map(c => c.slice(0, 2))).toEqual([['/network/integrated-design/take', { project: 'My site', seen: 'the digest' }]])
    expect(actions.saveProjectQuietly).toHaveBeenCalledExactlyOnceWith('My site')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.queryByRole('button', { name: USE_DESIGN })).toBeNull()
    expect(screen.getByTestId('design-taken').textContent).toContain('are in the project now')
    // Why it is out of date is the design itself: nobody has to find out what changed.
    expect(screen.queryByTestId('design-changed')).toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('design-taken')))
    expect(screen.queryByText(USE_NOT_SAVED)).toBeNull()
  })

  it('says when the project could not be saved afterwards', async () => {
    actions.saveProjectQuietly.mockResolvedValue(false)
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    fireEvent.click(lastOf(d))
    expect((await screen.findByText(USE_NOT_SAVED)).getAttribute('role')).toBe('alert')
    // Until a save works.
    act(() => useUIStore.setState({ lastSavedByProject: { 'My site': '2026-12-24T11:00:00Z' } }))
    expect(screen.queryByText(USE_NOT_SAVED)).toBeNull()
  })

  it('undo ends the warning too', async () => {
    actions.saveProjectQuietly.mockResolvedValue(false)
    const readAgain = show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    fireEvent.click(lastOf(d))
    await screen.findByText(USE_NOT_SAVED)
    design = current
    readAgain()
    await screen.findByRole('button', { name: USE_DESIGN })
    expect(screen.queryByText(USE_NOT_SAVED)).toBeNull()
  })

  it('a slow save shows that the design is in, not a refusal', async () => {
    let done: (ok: boolean) => void = () => {}
    actions.saveProjectQuietly.mockImplementation(() => new Promise(r => { done = r }))
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    list = { ready: false, reason: 'The project has changed since this design was made.' }
    fireEvent.click(lastOf(d))
    await screen.findByText('Saving the project…')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('design-taken')))
    await act(async () => done(true))
    await waitFor(() => expect(screen.queryByText('Saving the project…')).toBeNull())
  })

  it.each([true, false])('no answer to the click: it reads whether the design is in (%s)', async isIn => {
    http.post.mockImplementationOnce(async () => {
      if (isIn) design = { ...old, taken_at: '2026-12-24T10:00:00+00:00' }
      throw new Error('timeout of 30000ms exceeded')
    })
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    fireEvent.click(lastOf(d))
    if (isIn) {
      await waitFor(() => expect(actions.saveProjectQuietly).toHaveBeenCalledOnce())
      expect(screen.queryByRole('dialog')).toBeNull()
      expect(screen.getByTestId('design-taken')).toBeTruthy()
    } else {
      await d.findByText(USE_NOT_YET)
      expect(actions.saveProjectQuietly).not.toHaveBeenCalled()
    }
  })

  it('a goal that is not reached or decided is seen in the question, and one that is reached is quiet', async () => {
    for (const [name, loud] of [['switchgear_decides', true], ['not_reached', true], ['check_fails', true], ['reached', false]] as const) {
      design = examples[name]
      show()
      const d = await ask()
      const marks = await d.findByTestId('take-marks')
      expect(marks.textContent).toBe(design.answer!.marks.map(m => m.text).join(' · '))
      expect(marks.querySelectorAll('.text-warn').length, name).toBe(loud ? 1 : 0)
      cleanup()
    }
  })

  it('a project that becomes read-only while the question is open cannot take it', async () => {
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    act(() => useUIStore.setState({ readOnly: true }))
    await d.findByText(USE_READ_ONLY)
    expect(lastOf(d).disabled).toBe(true)
  })

  it('a refusal keeps the question open, says why and shows the list as it is now', async () => {
    http.post.mockRejectedValueOnce(refused(422, 'The project has changed since this list was made.'))
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    let answer: () => void = () => {}
    const before = http.get.getMockImplementation()!
    http.get.mockImplementation(async (url: string) => {
      if (url === `${URL}/take`) await new Promise<void>(r => { answer = r })
      return before(url)
    })
    list = { ...lists.eh_datacenter, headline: 'The design adds 4 units for € 20 m.', seen: 'another' }
    // As a real click does, and the button is off a moment later.
    lastOf(d).focus()
    fireEvent.click(lastOf(d))
    await d.findByText('The project has changed since this list was made.')
    // The old list is gone before the new one is there: nobody can agree to it.
    await d.findByText('Reading what changes…')
    expect(d.queryByText(lists.eh_datacenter.headline)).toBeNull()
    expect(lastOf(d).disabled).toBe(true)
    http.get.mockImplementation(before)
    answer()
    expect(document.activeElement).toBe(d.getByRole('button', { name: 'Cancel' }))
    await d.findByText('The design adds 4 units for € 20 m.')
    expect(actions.saveProjectQuietly).not.toHaveBeenCalled()
    fireEvent.click(lastOf(d))
    await waitFor(() => expect(http.post.mock.lastCall?.[1]).toEqual({ project: 'My site', seen: 'another' }))
  })

  it('any other failure has the page’s own words', async () => {
    http.post.mockRejectedValueOnce(refused(500, 'Traceback'))
    show()
    const d = await ask()
    await d.findByText(lists.eh_datacenter.headline)
    fireEvent.click(lastOf(d))
    await d.findByText(USE_FAILED)
  })

  it('a design that cannot go in says why, and there is nothing to agree to', async () => {
    list = { ready: false, reason: 'The project has 2 units called “Solar”. Give each its own name first.' }
    show()
    const d = await ask()
    await d.findByText('The project has 2 units called “Solar”. Give each its own name first.')
    expect(d.queryByRole('button', { name: USE_DESIGN })).toBeNull()
    expect(d.getByRole('button', { name: 'Close' })).toBeTruthy()
  })

  it('a list that cannot be read offers nothing either', async () => {
    http.get.mockImplementation(async (url: string) => {
      if (url === `${URL}/take`) throw refused(500, 'Traceback')
      return { data: url === URL ? design : run }
    })
    show()
    const d = await ask()
    await d.findByText(USE_LIST_FAILED)
    expect(lastOf(d).disabled).toBe(true)
  })

  it.each([
    ['out of date', () => { design = old }],
    ['already in the project', () => { design = { ...old, taken_at: '2026-12-24T10:00:00+00:00' } }],
    ['read-only', () => { useUIStore.setState({ readOnly: true }) }],
    ['a run goes on', () => { run = { ...IDLE, state: 'queued', job_id: 'a' } }],
  ])('has no button when it could do nothing: %s', async (_, set) => {
    set()
    show()
    await screen.findByTestId('design-answer')
    if (_ === 'a run goes on') await screen.findByTestId('integrated-run-steps')
    expect(screen.queryByRole('button', { name: USE_DESIGN })).toBeNull()
  })

  it('has the button for every design that is current, whatever its marks', async () => {
    for (const d of Object.values(examples).filter(x => x.state === 'current')) {
      design = d
      show()
      await screen.findByTestId('design-answer')
      expect(button()).toBeTruthy()
      cleanup()
    }
  })

  it('Summary says that the design is in the project', async () => {
    design = { ...old, taken_at: '2026-12-24T10:00:00+00:00' }
    render(<QueryClientProvider client={new QueryClient()}><IntegratedDesignLine open={vi.fn()} /></QueryClientProvider>)
    expect((await screen.findByTestId('design-summary-line')).textContent).toContain('Out of date, its units are in the project · ')
  })
})
