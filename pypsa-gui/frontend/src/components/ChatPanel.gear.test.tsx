// Walkthrough C-01/C-02: the ⚙ popover was anchored left-0 under a gear near
// the left of the dock toolbar, so a 16rem panel ran off the right edge of the
// window; and it ignored Escape and outside clicks, so it lingered over other
// menus.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { useChatStore } from '../store/chatStore'
import { createChatStream, getChatHealth, getChatHistory, putApiKeySettings } from '../api/chat'
import { getChatProfiles } from '../api/llmSettings'
import ChatPanel from './ChatPanel'

vi.mock('../api/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/chat')>()
  return {
    ...actual,
    createChatStream: vi.fn(() => () => {}),
    getChatHistory: vi.fn().mockResolvedValue({ turns: [], last_session_id: null, bound_project: null }),
    postChatAbort: vi.fn(),
    getApiKeySettings: vi.fn().mockResolvedValue({
      configured: false, source: null, hint: null,
      overridden_by_environment: false, storage_path: '/tmp/user.env',
    }),
    putApiKeySettings: vi.fn().mockResolvedValue({
      configured: true, source: 'settings', hint: '…wxyz',
      overridden_by_environment: false, storage_path: '/tmp/user.env',
    }),
    deleteApiKeySettings: vi.fn(),
    getChatHealth: vi.fn(),
    getWorkflowMenu: vi.fn().mockResolvedValue({ context: 'expert', workflows: [
      { id: 'hub-design', title: 'Hub design, step by step', intent: 'i', opening_request: 'go', steps: [] }] }),
  }
})
vi.mock('../api/llmSettings', () => ({ getChatProfiles: vi.fn() }))
vi.mock('../api/uploads', () => ({
  deleteUpload: vi.fn(),
  getUploadBlobUrl: vi.fn(),
  listUploads: vi.fn().mockResolvedValue([]),
  uploadFile: vi.fn(),
  UploadError: class UploadError extends Error {},
}))


let client: QueryClient
function renderPanel() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><ChatPanel /></QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: null, assistantDockOpen: true })
  useChatStore.setState({ sessionId: null, pending: null, messages: [], streaming: false, streamCleanup: null, error: null })
  vi.mocked(getChatHealth).mockReset().mockResolvedValue({
    ok: true, anthropic_api_key_present: true, default_model: 'd', confirmation_ttl_seconds: 300,
    active_profile: { id: 'anthropic-sonnet', label: 'Default', wire: 'anthropic' }, chat_ready: true,
  } as never)
  vi.mocked(getChatProfiles).mockReset().mockResolvedValue({
    active_profile_id: 'anthropic-sonnet',
    profiles: [{ id: 'anthropic-sonnet', label: 'Default', wire: 'anthropic' }],
  } as never)
})
afterEach(() => { cleanup(); useChatStore.setState({ profileId: null }) })

describe('chat panel gear popover', () => {
  it('anchors to the right so it stays inside a right-hand dock', async () => {
    const user = userEvent.setup()
    renderPanel()
    await user.click(screen.getByTestId('chat-gear'))
    const pop = screen.getByTestId('chat-gear-popover')
    expect(pop.className).toContain('right-0')
    expect(pop.className).not.toContain('left-0')
  })

  it('closes on Escape and returns focus to the gear', async () => {
    const user = userEvent.setup()
    renderPanel()
    await user.click(screen.getByTestId('chat-gear'))
    await user.keyboard('{Escape}')
    expect(screen.queryByTestId('chat-gear-popover')).toBeNull()
    expect(document.activeElement).toBe(screen.getByTestId('chat-gear'))
  })

  it('closes on a click outside, but not on a click inside', async () => {
    const user = userEvent.setup()
    renderPanel()
    await user.click(screen.getByTestId('chat-gear'))
    await user.click(screen.getByTestId('chat-gear-popover'))
    expect(screen.getByTestId('chat-gear-popover')).toBeTruthy()
    await user.click(screen.getByTestId('chat-input'))
    expect(screen.queryByTestId('chat-gear-popover')).toBeNull()
  })
})
