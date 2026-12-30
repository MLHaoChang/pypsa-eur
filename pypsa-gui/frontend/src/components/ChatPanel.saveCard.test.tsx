/** CHAT-COPY-1: a confirmation frame's open_project reaches the card, which then says what a forced save replaces. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { useChatStore } from '../store/chatStore'
import { createChatStream, getChatHistory } from '../api/chat'
import ChatPanel from './ChatPanel'

const speech: { onFinal?: (text: string) => void } = {}
vi.mock('../api/reliability', () => ({
  CHECKED_ANSWERS_QUERY_KEY: ['chat', 'checked-answer-capabilities'],
  getCheckedAnswerCapabilities: vi.fn().mockResolvedValue({ version: 1, mode: 'disabled',
    profiles: {} }),
}))
vi.mock('../hooks/useSpeechToText', () => ({
  useSpeechToText: (options: { onFinal?: (text: string) => void }) => {
    speech.onFinal = options.onFinal
    return { available: true, supported: true, listening: false, interim: '',
      permissionDenied: false, toggle: vi.fn(), stop: vi.fn() }
  },
}))
vi.mock('../api/dictation', () => ({
  getDictationConfig: vi.fn().mockResolvedValue({ available: false, model: '',
    languages: ['en'], max_bytes: 10485760, max_recording_seconds: 120 }),
}))
vi.mock('../api/chat', async importOriginal => ({
  ...await importOriginal<typeof import('../api/chat')>(),
  createChatStream: vi.fn(() => () => {}),
  getChatHistory: vi.fn(), postChatAbort: vi.fn(), postChatConfirm: vi.fn(),
  getApiKeySettings: vi.fn().mockResolvedValue({ configured: true, source: 'env', hint: 'test',
    overridden_by_environment: false, storage_path: '/tmp/synthetic' }),
}))
vi.mock('../api/uploads', () => ({
  deleteUpload: vi.fn(), getUploadBlobUrl: vi.fn(),
  listUploads: vi.fn().mockResolvedValue([]), uploadFile: vi.fn(),
  UploadError: class UploadError extends Error {},
}))
vi.mock('../api/network', () => ({ networkApi: {
  getMeta: vi.fn().mockResolvedValue({ name: 'Demo', bus_count: 1, snapshot_count: 2 }),
} }))
vi.mock('../api/simulation', () => ({ simulationApi: {
  getStatus: vi.fn().mockResolvedValue({ running: false, status: 'idle', dispatch: 'none' }),
} }))

function emit(event: string, data: Record<string, unknown>) {
  const calls = vi.mocked(createChatStream).mock.calls
  act(() => calls[calls.length - 1][1]({ event, data }))
}
async function turn(mode: 'guided' | 'expert') {
  useUIStore.setState({ uiMode: mode })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><ChatPanel /></QueryClientProvider>)
  fireEvent.change(await screen.findByTestId('chat-input'), { target: { value: 'Save the project.' } })
  fireEvent.click(screen.getByTestId('chat-send'))
  await waitFor(() => expect(vi.mocked(createChatStream)).toHaveBeenCalled())
  emit('session_init', { session_id: 'save-session', model: 'synthetic', turn_id: 'turn-1' })
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(getChatHistory).mockResolvedValue({ turns: [], last_session_id: null,
    bound_project: null, history_gap: 0, pending_turn: null })
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: null,
    selectedComponent: null, assistantDockOpen: true, projectMismatch: null })
  useChatStore.setState({ sessionId: 'save-session', pending: null, messages: [], error: null,
    profileId: null, streaming: false, streamCleanup: null,
    usage: { input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cache_create_tokens: 0, reported: true } })
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

const KEEPS = 'Save the project B, overwriting its saved version'

it.each(['guided', 'expert'] as const)('%s: the card names the stored results the save removes', async (mode) => {
  await turn(mode)
  emit('tool_pending_confirmation', { tool_use_id: 'tu-0', tool_name: 'save_project',
    args: { name: 'B', replace_results: true }, safety_tier: 'destructive', confirmation_token: 'token-1', ttl_seconds: 300,
    open_project: null, results_dropped: ['lost load', 'adequacy'] })
  expect(document.getElementById('chat-confirmation-title')?.textContent)
    .toBe('Save the project B. This removes its stored results: lost load, adequacy')
})

it.each([
  ['guided', 'B', KEEPS], ['expert', 'B', KEEPS],
  ['guided', 'A', `${KEEPS} and its chat history`], ['expert', 'A', `${KEEPS} and its chat history`],
] as const)('%s: a forced save of B while the server has %s open', async (mode, open, want) => {
  await turn(mode)
  emit('tool_pending_confirmation', { tool_use_id: 'tu-0', tool_name: 'save_project',
    args: { name: 'B', force: true }, safety_tier: 'destructive', confirmation_token: 'token-1', ttl_seconds: 300,
    open_project: open })
  expect(document.getElementById('chat-confirmation-title')?.textContent).toBe(want)
})
