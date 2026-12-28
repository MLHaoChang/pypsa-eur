import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { useUIStore } from '../store/uiStore'
import { useChatStore } from '../store/chatStore'
import ChatPanel from './ChatPanel'

// LC-12: when a chat plan's job ends, the panel continues the conversation by
// itself, once. Nobody typed it, so the transcript shows a muted marker, never
// a user bubble; it waits while the user is typing.

vi.mock('../api/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/chat')>()
  return {
    ...actual,
    createChatStream: vi.fn(() => () => {}),
    getChatHistory: vi.fn().mockResolvedValue({
      turns: [], last_session_id: null, bound_project: null,
      history_gap: 0, pending_turn: null,
    }),
    listContinuations: vi.fn().mockResolvedValue([]),
    dismissContinuation: vi.fn().mockResolvedValue(true),
    postChatAbort: vi.fn(),
    postChatConfirm: vi.fn(),
    getApiKeySettings: vi.fn().mockResolvedValue({
      configured: true, source: 'env', hint: 'abcd',
      overridden_by_environment: false, storage_path: '/tmp/user.env',
    }),
    putApiKeySettings: vi.fn(),
    deleteApiKeySettings: vi.fn(),
  }
})

vi.mock('react-hot-toast', () => ({ default: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('../api/uploads', () => ({
  deleteUpload: vi.fn(),
  getUploadBlobUrl: vi.fn(),
  listUploads: vi.fn().mockResolvedValue([]),
  uploadFile: vi.fn(),
  UploadError: class UploadError extends Error {},
}))

vi.mock('../api/network', () => ({
  networkApi: {
    getMeta: vi.fn().mockResolvedValue({ name: 'Demo', bus_count: 9, snapshot_count: 24 }),
  },
}))
vi.mock('../api/simulation', () => ({
  simulationApi: {
    getStatus: vi.fn().mockResolvedValue({
      running: false, status: 'completed', condition: 'optimal',
      objective: 1, solve_time: 1, dispatch: 'fresh',
    }),
  },
}))

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ChatPanel />
    </QueryClientProvider>,
  )
}

const due = { job_id: 'fg:0123abcd', status: 'completed', task_id: 't-1',
  message: 'job fg:0123abcd finished: completed (plan: Raise L1 and L2)' }

beforeEach(async () => {
  const chat = await import('../api/chat')
  vi.mocked(chat.listContinuations).mockResolvedValue([])
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: null })
  useChatStore.setState({
    sessionId: 'sess-1', pending: null, messages: [], error: null,
    streaming: false, streamCleanup: null,
    usage: {
      input_tokens: 0, output_tokens: 0,
      cache_read_tokens: 0, cache_create_tokens: 0, reported: true,
    },
  })
})

afterEach(() => { cleanup(); vi.clearAllMocks() })

it('sends a due continuation with no message and shows a marker, not a user bubble', async () => {
  const chat = await import('../api/chat')
  vi.mocked(chat.listContinuations).mockResolvedValue([due])
  renderPanel()
  await vi.waitFor(() => expect(chat.createChatStream).toHaveBeenCalledTimes(1))
  const body = vi.mocked(chat.createChatStream).mock.calls[0][0]
  expect(body.continuation_job_id).toBe(due.job_id)
  expect(body).not.toHaveProperty('message')
  const shown = useChatStore.getState().messages
  expect(shown.map((m) => [m.role, m.content])).toEqual([['system', 'The solve finished · continuing']])
  expect(screen.queryByText(/fg:0123abcd/)).toBeNull()
})

it('holds the continuation while the composer has text', async () => {
  const chat = await import('../api/chat')
  const user = (await import('@testing-library/user-event')).default.setup()
  renderPanel()
  const box = await screen.findByRole('textbox') as HTMLTextAreaElement
  await user.type(box, 'half a thought')
  vi.mocked(chat.listContinuations).mockResolvedValue([due])
  // A new session id re-checks at once (the panel's reopen path).
  act(() => { useChatStore.setState({ sessionId: 'sess-2' }) })
  await vi.waitFor(() => expect(chat.listContinuations).toHaveBeenCalledWith('sess-2'))
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  expect(chat.createChatStream).not.toHaveBeenCalled()
  expect(box.value).toBe('half a thought')
})

it('replays a continuation turn from history as the marker', async () => {
  const chat = await import('../api/chat')
  useChatStore.setState({ messages: [] })
  vi.mocked(chat.getChatHistory).mockResolvedValue({
    turns: [{ user: due.message, assistant: [{ type: 'text', text: 'The re-solve finished.' }], ts: 1 }],
    last_session_id: 'sess-1', bound_project: 'Demo', history_gap: 0, pending_turn: null,
  } as never)
  renderPanel()
  await vi.waitFor(() => expect(useChatStore.getState().messages.length).toBeGreaterThan(0))
  const [first] = useChatStore.getState().messages
  expect([first.role, first.content]).toEqual(['system', 'The solve finished · continuing'])
})

// ── A turn the server refused because no place was free ────────────────────

const busy = (call: number) => async () => {
  const chat = await import('../api/chat')
  const onFrame = vi.mocked(chat.createChatStream).mock.calls[call][1]
  act(() => {
    onFrame({ event: 'error', data: { error_kind: 'chat_server_busy', message: 'The assistant is busy.' } })
    onFrame({ event: 'session_done', data: { reason: 'chat_server_busy' } })
  })
}

it('offers a refused continuation again and never resends it by itself', async () => {
  const chat = await import('../api/chat')
  vi.mocked(chat.listContinuations).mockResolvedValue([due])
  useChatStore.setState({ messages: [{ id: 'u1', role: 'user', content: 'Raise L1 and L2', ts: 1 }] as never })
  renderPanel()
  await vi.waitFor(() => expect(chat.createChatStream).toHaveBeenCalledTimes(1))
  await busy(0)()

  expect(screen.getByText('The plan did not continue')).toBeTruthy()
  expect(useChatStore.getState().streaming).toBe(false)
  // The "continuing" marker is gone, and re-checking what is due sends nothing.
  expect(useChatStore.getState().messages.map((m) => m.content)).toEqual(['Raise L1 and L2'])
  act(() => { useChatStore.setState({ sessionId: 'sess-2' }) })
  await vi.waitFor(() => expect(chat.listContinuations).toHaveBeenCalledWith('sess-2'))
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  expect(chat.createChatStream).toHaveBeenCalledTimes(1)

  act(() => { screen.getByTestId('chat-error-retry').click() })
  await vi.waitFor(() => expect(chat.createChatStream).toHaveBeenCalledTimes(2))
  expect(vi.mocked(chat.createChatStream).mock.calls[1][0].continuation_job_id).toBe(due.job_id)
})

it('sends a refused voice message again as it was, without dropping the turn before it', async () => {
  const chat = await import('../api/chat')
  const rewind = vi.spyOn(chat, 'postChatRewind').mockResolvedValue({ ok: true, dropped: 1 } as never)
  useChatStore.setState({ messages: [
    { id: 'u1', role: 'user', content: 'first', ts: 1 },
    { id: 'a1', role: 'assistant', content: 'answer', ts: 2 },
  ] as never })
  renderPanel()
  await screen.findByRole('textbox')
  await vi.waitFor(() => {
    act(() => { window.dispatchEvent(new CustomEvent('companion:live-utterance', { detail: 'second' })) })
    expect(chat.createChatStream).toHaveBeenCalled()
  })
  const sent = vi.mocked(chat.createChatStream).mock.calls[0][0]
  expect(sent.utterance_id).toBeTruthy()
  await busy(0)()
  expect(useChatStore.getState().streaming).toBe(false)

  act(() => { screen.getByTestId('chat-error-retry').click() })
  await vi.waitFor(() => expect(chat.createChatStream).toHaveBeenCalledTimes(2))
  const again = vi.mocked(chat.createChatStream).mock.calls[1][0]
  expect([again.message, again.utterance_id, again.generation])
    .toEqual(['second', sent.utterance_id, sent.generation])
  expect(rewind).not.toHaveBeenCalled()
  expect(useChatStore.getState().messages.map((m) => m.content)).toEqual(['first', 'answer', 'second'])
})

const other = { ...due, job_id: 'fg:4567cdef', task_id: 't-2' }

it.each([
  ['nothing is waiting', [], null],
  ['only another step is waiting', [other], null],
  ['another step is listed before it', [other, due], due.job_id],
  ['the check failed', 'down', due.job_id],
] as const)('sends the refused step or says it is no longer waiting: %s', async (_name, waiting, sent) => {
  const chat = await import('../api/chat')
  vi.mocked(chat.listContinuations).mockResolvedValue([due])
  useChatStore.setState({ messages: [{ id: 'u1', role: 'user', content: 'Raise L1 and L2', ts: 1 }] as never })
  renderPanel()
  await vi.waitFor(() => expect(chat.createChatStream).toHaveBeenCalledTimes(1))
  await busy(0)()
  // Text in the composer holds the other step back, so only the click can send.
  const user = (await import('@testing-library/user-event')).default.setup()
  await user.type(screen.getByRole('textbox'), 'half a thought')
  if (waiting === 'down') vi.mocked(chat.listContinuations).mockRejectedValue(new Error('down'))
  else vi.mocked(chat.listContinuations).mockResolvedValue([...waiting])
  act(() => { useChatStore.setState({ sessionId: 'sess-2' }) })
  await vi.waitFor(() => expect(chat.listContinuations).toHaveBeenCalledWith('sess-2'))
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })

  act(() => { screen.getByTestId('chat-error-retry').click() })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  expect(screen.queryByTestId('chat-error-banner')).toBeNull()
  const calls = vi.mocked(chat.createChatStream).mock.calls.slice(1)
  expect(calls.map(([body]) => body.continuation_job_id)).toEqual(sent ? [sent] : [])
  if (sent) expect(toast).not.toHaveBeenCalled()
  else expect(toast).toHaveBeenCalledExactlyOnceWith('This plan step is no longer waiting, so nothing was sent.')
})
