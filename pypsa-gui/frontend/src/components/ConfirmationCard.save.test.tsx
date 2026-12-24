// CHAT-COPY-1: a forced save over another project also replaces its chat, so
// the card compares the name with the project the server has open and says what
// will happen. The tab's own project does not count.
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { ConfirmationCard } from './ConfirmationCard'
import { useChatStore } from '../store/chatStore'
import { useUIStore } from '../store/uiStore'
vi.mock('../api/chat', () => ({ postChatConfirm: vi.fn().mockResolvedValue({ ok: true }) }))

afterEach(() => {
  cleanup()
  useChatStore.setState({ pending: null })
  useUIStore.setState({ currentProject: null })
})

const KEEPS = 'Save the project B, overwriting its saved version'
const REPLACES = 'Save the project B, overwriting its saved version and its chat history'

it.each(['guided', 'expert'] as const)('%s: the forced-save card names the chat only for another project', (uiMode) => {
  // The tab shows B throughout. null: another tab imported a network, so the
  // server has no open project. undefined: the server did not say.
  for (const [open, want] of [['B', KEEPS], ['A', REPLACES], [null, REPLACES], [undefined, REPLACES]] as const) {
    useUIStore.setState({ assistantDockOpen: true, uiMode, projectMismatch: null, currentProject: 'B' })
    useChatStore.setState({ sessionId: 's', pending: { tool_use_id: 'c', tool_name: 'save_project',
      args: { name: 'B', force: true }, safety_tier: 'destructive', confirmation_token: 't', open_project: open,
      ttl_seconds: 300, expires_at_epoch_ms: Date.now() + 300_000 } })
    render(<ConfirmationCard />)
    expect(document.getElementById('chat-confirmation-title')!.textContent).toBe(want)
    expect(screen.getByTestId('chat-typed-confirmation')).toBeTruthy()
    cleanup()
  }
})
