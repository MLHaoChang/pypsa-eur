// Run progress slice 6, PR B: the finish line in chat and voice (UX 36 GO 1–5).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, renderHook, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { SolveJob } from '../../api/solveQueue'
import { useChatStore } from '../../store/chatStore'
import { useUIStore } from '../../store/uiStore'
import * as speechOut from '../../utils/speechOut'
import { RunNoticeStack } from './RunNotices'
import { awayNotice, noticeFromJob, resetRunNotices, useRunNotices } from './runNoticeStore'
import {
  SPOKEN_LINE_MAX_WAIT_MS, announceRunEnd, resetRunChatLine, runChatLine, setLiveVoiceOn, spokenRunLine,
  useRunChatLine,
} from './runChatLine'

const job = (over: Partial<SolveJob> = {}): SolveJob => ({
  id: 'j1', project_id: 'Campus A', project_key: 'o:p', kind: 'campus', status: 'completed', position: null,
  objective: null, solve_time: null, condition: null, error: 'Traceback: HiGHS status 7',
  enqueued_at: 100, started_at: 1000, finished_at: 1360, can_dismiss: true, started_by_me: true, ...over,
} as SolveJob)

const systemLines = () => useChatStore.getState().messages.filter(m => m.role === 'system').map(m => m.content)
const noTurn = () => false

let speak: ReturnType<typeof vi.spyOn>
let speaking = false

beforeEach(() => {
  resetRunNotices()
  resetRunChatLine()
  useChatStore.setState({ messages: [], streaming: false })
  useUIStore.setState({ assistantSpeakEnabled: true, browserNotify: false, currentProject: 'Campus A' })
  speaking = false
  speak = vi.spyOn(speechOut, 'speak').mockImplementation(() => {})
  vi.spyOn(speechOut, 'isSpeaking').mockImplementation(() => speaking)
})
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers() })

describe('the chat line', () => {
  it.each(['completed', 'failed', 'interrupted'] as const)('says what the toast says for a %s run', (status) => {
    renderHook(() => useRunChatLine(noTurn))
    useRunNotices.getState().push(noticeFromJob(job({ id: status, status }))!)
    render(<QueryClientProvider client={new QueryClient()}><RunNoticeStack /></QueryClientProvider>)
    const toast = screen.getByTestId(`run-notice-${status}`).querySelector('span')!.textContent
    expect(systemLines()).toEqual([toast])
  })

  it('is plain text: no link, no action, no model turn', () => {
    renderHook(() => useRunChatLine(noTurn))
    useRunNotices.getState().push(noticeFromJob(job())!)
    const [m] = useChatStore.getState().messages
    expect(m).toMatchObject({ role: 'system', content: 'Campus study finished: Campus A · 6 min' })
    expect(useChatStore.getState().streaming).toBe(false)
    expect(m.content).not.toMatch(/Open results|\]\(|http/)
  })

  it('has no line for the away summary', () => {
    renderHook(() => useRunChatLine(noTurn))
    useRunNotices.getState().push(awayNotice([job()]))
    expect(runChatLine(awayNotice([job()]))).toBeNull()
    expect(systemLines()).toEqual([])
  })

  it('is added once per run, and never for a notice already on screen at mount (no replay)', () => {
    useRunNotices.getState().push(noticeFromJob(job({ id: 'before' }))!)
    const { unmount } = renderHook(() => useRunChatLine(noTurn))
    expect(systemLines()).toEqual([])
    const n = noticeFromJob(job({ id: 'j2', status: 'failed' }))!
    useRunNotices.getState().push(n)
    useRunNotices.getState().dismiss(n.id)
    useRunNotices.getState().push(n)
    unmount()
    renderHook(() => useRunChatLine(noTurn))
    announceRunEnd(n, false)
    expect(systemLines()).toEqual(['Campus study failed: Campus A'])
  })

  it('lists runs that end together in the order they ended', () => {
    renderHook(() => useRunChatLine(noTurn))
    useRunNotices.setState({ notices: [noticeFromJob(job({ id: 'b', status: 'failed' }))!, noticeFromJob(job({ id: 'a' }))!] })
    expect(systemLines()).toEqual(['Campus study finished: Campus A · 6 min', 'Campus study failed: Campus A'])
  })
})

describe('the spoken line', () => {
  it('goes through the speech cleaner: "·" is not read and "min" is said in full', () => {
    expect(spokenRunLine('Campus study finished: Campus A · 6 min')).toBe('Campus study finished: Campus A. 6 minutes')
    expect(spokenRunLine('Solve finished: X · 1 min')).toBe('Solve finished: X. 1 minute')
    expect(spokenRunLine('Solve finished: X · under a minute')).toBe('Solve finished: X. under a minute')
    expect(spokenRunLine('Solve finished: X · 6 min')).not.toContain('·')
  })

  it('is spoken once while Live speech is on, and never with speech output off', () => {
    setLiveVoiceOn(true)
    announceRunEnd(noticeFromJob(job())!, false)
    announceRunEnd(noticeFromJob(job())!, false)
    expect(speak).toHaveBeenCalledTimes(1)
    expect(speak).toHaveBeenCalledWith('Campus study finished: Campus A. 6 minutes')
    useUIStore.setState({ assistantSpeakEnabled: false })
    announceRunEnd(noticeFromJob(job({ id: 'j2' }))!, false)
    expect(speak).toHaveBeenCalledTimes(1)
  })

  it('is spoken in a dictated turn, and not without a voice session', () => {
    announceRunEnd(noticeFromJob(job({ id: 'quiet' }))!, false)
    expect(speak).not.toHaveBeenCalled()
    expect(systemLines()).toHaveLength(1)
    announceRunEnd(noticeFromJob(job({ id: 'voiced', status: 'failed' }))!, true)
    expect(speak).toHaveBeenCalledWith('Campus study failed: Campus A')
  })

  it('waits while a reply is spoken or a turn streams, then speaks', () => {
    vi.useFakeTimers()
    setLiveVoiceOn(true)
    speaking = true
    useChatStore.setState({ streaming: true })
    announceRunEnd(noticeFromJob(job())!, false)
    vi.advanceTimersByTime(2000)
    expect(speak).not.toHaveBeenCalled()
    speaking = false
    vi.advanceTimersByTime(2000)
    expect(speak).not.toHaveBeenCalled()
    useChatStore.setState({ streaming: false })
    vi.advanceTimersByTime(600)
    expect(speak).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(5000)
    expect(speak).toHaveBeenCalledTimes(1)
  })

  it('is dropped when the voice session ends first', () => {
    vi.useFakeTimers()
    setLiveVoiceOn(true)
    speaking = true
    announceRunEnd(noticeFromJob(job({ id: 'live' }))!, false)
    setLiveVoiceOn(false)
    announceRunEnd(noticeFromJob(job({ id: 'turn' }))!, true)
    useUIStore.setState({ assistantSpeakEnabled: false })
    speaking = false
    vi.advanceTimersByTime(2000)
    expect(speak).not.toHaveBeenCalled()
    expect(systemLines()).toHaveLength(2)
  })

  it('is dropped when it waited too long to be news', () => {
    vi.useFakeTimers()
    setLiveVoiceOn(true)
    speaking = true
    announceRunEnd(noticeFromJob(job())!, false)
    vi.advanceTimersByTime(SPOKEN_LINE_MAX_WAIT_MS + 1000)
    speaking = false
    vi.advanceTimersByTime(2000)
    expect(speak).not.toHaveBeenCalled()
  })
})
