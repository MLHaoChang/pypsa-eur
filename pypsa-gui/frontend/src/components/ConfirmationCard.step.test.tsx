// Live-voice 24 PR-A (GK B (110) ask 2, UX 57): a sensitivity step's card heads
// with the server's two sentences, shown as is, in Expert and Guided alike; a
// card whose step is unreadable says so and cannot be approved.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { ConfirmationCard, stepCardOf } from './ConfirmationCard'
import { useChatStore } from '../store/chatStore'
import { useUIStore } from '../store/uiStore'

vi.mock('../api/chat', () => ({ postChatConfirm: vi.fn().mockResolvedValue({ ok: true }) }))

const SAYS = 'Run one sensitivity step: Capex +15\u00a0%, on a copy of the saved project, with the other drivers '
  + 'at the base. Its NPV and IRR are absolute values for this step, and the base case does not change.'
const UNAVAILABLE = 'The details of this step are unavailable. Deny it and ask again.'

function setPending(step_card?: unknown) {
  useChatStore.setState({ sessionId: 'session-1', pending: {
    tool_use_id: 'call-1', tool_name: 'run_investment_sensitivity_step',
    args: { driver: 'capex', side: 'high' }, safety_tier: 'execution',
    confirmation_token: 'token-1', ttl_seconds: 300,
    expires_at_epoch_ms: Date.now() + 300_000, step_card,
  } })
}

beforeEach(() => {
  useUIStore.setState({ assistantDockOpen: true, uiMode: 'expert', projectMismatch: null })
})
afterEach(cleanup)

it.each(['expert', 'guided'] as const)('heads with the server step in %s', (uiMode) => {
  useUIStore.setState({ uiMode })
  setPending({ says: SAYS, key: 'capex:high', driver: 'capex', side: 'high', step: 0.15,
    mode: 'relative', unit: '%', basis: 'absolute' })
  render(<ConfirmationCard />)
  expect(document.getElementById('chat-confirmation-title')?.textContent).toBe(SAYS)
  expect(screen.queryByRole('alert')).toBeNull()
  expect((screen.getByTestId('chat-confirm-approve') as HTMLButtonElement).disabled).toBe(false)
})

it.each([
  ['expert', { key: 'capex:high' }],
  ['guided', { says: '' }],
  ['expert', undefined],
  ['guided', undefined],
] as const)('an unreadable step in %s cannot be approved', (uiMode, card) => {
  useUIStore.setState({ uiMode })
  setPending(card)
  render(<ConfirmationCard />)
  expect(screen.getByRole('alert').textContent?.trim()).toBe(UNAVAILABLE)
  expect((screen.getByTestId('chat-confirm-approve') as HTMLButtonElement).disabled).toBe(true)
})

it('reads only the sentence it shows', () => {
  expect(stepCardOf({ says: SAYS, fingerprint: 'f' })).toEqual({ says: SAYS })
  expect(stepCardOf({ says: 3 })).toBeNull()
  expect(stepCardOf('x')).toBeNull()
})
