import { afterEach, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { ConfirmationCard, argLabel, argShortened, argValue } from './ConfirmationCard'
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
  expect(argValue([{ a: 1 }, { a: 2 }])).toBe('2 items')
  expect(argValue({ a: 1 })).toBe('1 field')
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
it('Expert card folds the full request when a row was shortened', () => {
  useUIStore.setState({ assistantDockOpen: true, uiMode: 'expert', projectMismatch: null })
  useChatStore.setState({ sessionId: 's', pending: { tool_use_id: 'c', tool_name: 'apply_project_changes',
    args: { changes: [{ name: 'G1', value: 20 }] }, safety_tier: 'execution', confirmation_token: 't',
    ttl_seconds: 300, expires_at_epoch_ms: Date.now() + 300_000 } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-confirmation-args').textContent).toBe('Changes: 1 item')
  const fold = screen.getByTestId('chat-confirmation-full-request')
  expect(fold.querySelector('summary')!.textContent).toBe('Full request')
  expect(fold.querySelector('pre')!.textContent).toContain('"value": 20')
  expect(fold.hasAttribute('open')).toBe(false)
})
it('argShortened flags only rows that lose detail', () => {
  expect(argShortened('x')).toBe(false)
  expect(argShortened(['a', 'b'])).toBe(false)
  expect(argShortened(['a', 'b', 'c', 'd', 'e', 'f'])).toBe(true)
  expect(argShortened({ a: 1 })).toBe(true)
})
