import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { decisionStudiesApi } from '../../api/decisionStudies'
import { useUIStore } from '../../store/uiStore'
import { useDecisionStore } from './decisionStore'
import { GUIDED_QUESTIONS, type DecisionEntry, useDecisionEntry } from './useDecisionEntry'

const auth = vi.hoisted(() => ({ enabled: false }))
vi.mock('../../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ authEnabled: auth.enabled }),
}))

const question = GUIDED_QUESTIONS[0]
const project = 'test-campus'
const accountsReason = 'Decision studies are not available in multi-user mode yet. Use the desktop app for now.'
const noProjectReason = 'Create or open a project first: the study needs one to authorise it (nothing in it is changed).'
const readFailedReason = 'Could not check whether decision studies are available. Try again.'

function renderEntry(path: string | null = project) {
  const client = new QueryClient({ defaultOptions: { queries: { gcTime: Infinity, retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return renderHook(() => useDecisionEntry(path), { wrapper })
}

function expectCannotStart(entry: DecisionEntry) {
  expect(entry.ready).toBe(false)
  act(() => expect(entry.start(question)).toBe(false))
  expect(useDecisionStore.getState().draft).toBeNull()
  expect(useUIStore.getState().activeSlidePanel).toBeNull()
}

beforeEach(() => {
  auth.enabled = false
  useDecisionStore.setState({ draft: null, active: null, view: null })
  useUIStore.setState({ activeSlidePanel: null })
})

afterEach(() => vi.restoreAllMocks())

describe('decision-study entry', () => {
  it('explains why accounts mode blocks a start and never probes an unavailable route', () => {
    auth.enabled = true
    const availability = vi.spyOn(decisionStudiesApi, 'availability').mockResolvedValue({ available: true })
    const { result } = renderEntry()
    expect(result.current.reason).toBe(accountsReason)
    expectCannotStart(result.current)
    expect(availability).not.toHaveBeenCalled()
  })

  it('requires a project and does not probe or start without one', () => {
    const availability = vi.spyOn(decisionStudiesApi, 'availability').mockResolvedValue({ available: true })
    const { result } = renderEntry(null)
    expect(result.current.reason).toBe(noProjectReason)
    expectCannotStart(result.current)
    expect(availability).not.toHaveBeenCalled()
  })

  it('explains a server refusal and cannot start even with a project', async () => {
    const availability = vi.spyOn(decisionStudiesApi, 'availability').mockResolvedValue({
      available: false, code: 'decision_studies_unavailable', message: 'Disabled on this server',
    })
    const { result } = renderEntry()
    await waitFor(() => expect(result.current.reason).toBe(accountsReason))
    expect(availability).toHaveBeenCalledExactlyOnceWith(project)
    expectCannotStart(result.current)
  })

  it('explains a failed availability check and cannot start after the error', async () => {
    vi.spyOn(decisionStudiesApi, 'availability').mockRejectedValue(new Error('Network error'))
    const { result } = renderEntry()
    await waitFor(() => expect(result.current.reason).toBe(readFailedReason))
    expectCannotStart(result.current)
  })

  it('does not start while the availability answer is pending', () => {
    const availability = vi.spyOn(decisionStudiesApi, 'availability').mockImplementation(() => new Promise(() => {}))
    const { result } = renderEntry()
    expect(availability).toHaveBeenCalledExactlyOnceWith(project)
    expectCannotStart(result.current)
  })

  // DecisionEntry promises a disabled reason, but the pending check leaves both callers without one.
  it.fails('explains why the start is disabled while still checking availability', () => {
    vi.spyOn(decisionStudiesApi, 'availability').mockImplementation(() => new Promise(() => {}))
    const { result } = renderEntry()
    expect(result.current.reason ?? '').toMatch(/check|ask|wait/i)
  })

  it('creates one draft and opens the decision intake when the server says it is ready', async () => {
    vi.spyOn(decisionStudiesApi, 'availability').mockResolvedValue({ available: true })
    const { result } = renderEntry()
    await waitFor(() => expect(result.current.ready).toBe(true))
    expect(result.current.reason).toBeNull()

    const changed = vi.fn()
    const unsubscribe = useDecisionStore.subscribe(state => changed(state.draft))
    try {
      act(() => expect(result.current.start(question)).toBe(true))
    } finally {
      unsubscribe()
    }
    const draft = { pathProject: project, name: question.draftName, baseName: '' }
    expect(changed).toHaveBeenCalledExactlyOnceWith(draft)
    expect(useDecisionStore.getState().draft).toEqual(draft)
    expect(useDecisionStore.getState().view).toBe('intake')
    expect(useUIStore.getState().activeSlidePanel).toBe('decision')
  })
})
