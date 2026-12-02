import { afterEach, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { ConfirmationCard, argLabel, argValue } from './ConfirmationCard'
import { useChatStore } from '../store/chatStore'
import { useUIStore } from '../store/uiStore'
import { vi } from 'vitest'
vi.mock('../api/chat', () => ({ postChatConfirm: vi.fn().mockResolvedValue({ ok: true }) }))
afterEach(cleanup)
it('RAW-NAMES-1: Expert argument rows are words, not JSON', () => {
  expect(argLabel('project_id')).toBe('Project id')
  expect(argValue(true)).toBe('yes')
  expect(argValue(null)).toBe('none')
  expect(argValue(['a', 'b'])).toBe('a, b')
  expect(argValue({ a: 1, b: 2 })).toBe('2 fields')
  expect(argValue(42)).toBe('42')
})
it('Expert card lists arguments as rows without a JSON block', () => {
  useUIStore.setState({ assistantDockOpen: true, uiMode: 'expert', projectMismatch: null })
  useChatStore.setState({ sessionId: 's', pending: { tool_use_id: 'c', tool_name: 'solve_queue_enqueue',
    args: { project_id: 'alpha', dry_run: false }, safety_tier: 'execution', confirmation_token: 't',
    ttl_seconds: 300, expires_at_epoch_ms: Date.now() + 300_000 } })
  const { container } = render(<ConfirmationCard />)
  expect([...screen.getByTestId('chat-confirmation-args').querySelectorAll('li')].map(l => l.textContent))
    .toEqual(['Project id: alpha', 'Dry run: no'])
  expect(container.textContent).not.toMatch(/[{}"]/)
})
