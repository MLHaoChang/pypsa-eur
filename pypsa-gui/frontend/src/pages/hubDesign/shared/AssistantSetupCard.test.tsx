// UX M8 (U3; assessment G-1): Guided without a usable assistant. One setup
// card in the centre; "Let the assistant do this" is disabled with the
// reason; unknown readiness changes nothing.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { useUIStore } from '../../../store/uiStore'
import { AssistantSetupCard } from './AssistantSetupCard'
import { useHubDesignStore } from '../hubDesignStore'
import { DelegateButton, NO_ASSISTANT } from './CardShell'

const readiness = vi.hoisted(() => ({ ready: undefined as boolean | undefined }))
vi.mock('../../../hooks/useChatProfiles', async (orig) => ({
  ...(await orig<typeof import('../../../hooks/useChatProfiles')>()),
  useChatReadiness: () => ({ effectiveProfileId: null, ready: readiness.ready }),
}))

const authUser = vi.hoisted(() => ({ state: 'yes' as 'yes' | 'no' | 'unknown' }))
vi.mock('../../../auth/AuthProvider', () => ({
  useSuperAdminState: () => authUser.state,
}))

const mount = (ui: ReactElement) => render(
  <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)

beforeEach(() => {
  authUser.state = 'yes'
  useUIStore.setState({ uiMode: 'guided', assistantDockOpen: false })
  useHubDesignStore.setState({ setupCardDismissedFor: [] })
  localStorage.clear()
  sessionStorage.clear()
})
afterEach(() => cleanup())

describe('Guided without an assistant', () => {
  it('shows nothing while the user is still being read (issue 49)', () => {
    readiness.ready = false
    authUser.state = 'unknown'
    mount(<AssistantSetupCard />)
    expect(screen.queryByTestId('assistant-setup-card')).toBeNull()
  })

  it('offers a member no setup, only that an administrator can turn it on (issue 49)', () => {
    readiness.ready = false
    authUser.state = 'no' // an org admin is not enough: the key route is super-admin only
    mount(<AssistantSetupCard />)
    expect(screen.queryByTestId('assistant-setup-open')).toBeNull()
    expect(screen.getByTestId('assistant-setup-card').textContent).toContain('An administrator can turn the assistant on')
    expect(screen.getByTestId('assistant-setup-dismiss')).toBeTruthy()
  })

  it('shows the setup card, which opens the assistant panel', () => {
    readiness.ready = false
    mount(<AssistantSetupCard />)
    fireEvent.click(screen.getByTestId('assistant-setup-open'))
    expect(useUIStore.getState().assistantDockOpen).toBe(true)
  })

  it('shows once per session: a later section visit does not bring it back (F7)', () => {
    readiness.ready = false
    const { unmount } = mount(<AssistantSetupCard />)
    expect(screen.getByTestId('assistant-setup-card')).toBeTruthy()
    unmount()
    mount(<AssistantSetupCard />)
    expect(screen.queryByTestId('assistant-setup-card')).toBeNull()
  })

  it('can be dismissed, and stays away on the next step (UX review L1)', () => {
    readiness.ready = false
    const { unmount } = mount(<AssistantSetupCard />)
    fireEvent.click(screen.getByTestId('assistant-setup-dismiss'))
    expect(screen.queryByTestId('assistant-setup-card')).toBeNull()
    unmount()
    mount(<AssistantSetupCard />)
    expect(screen.queryByTestId('assistant-setup-card')).toBeNull()
  })

  it('holds the dismissal per project, across a reload (UM08-CHROME-1)', () => {
    readiness.ready = false
    useUIStore.setState({ currentProject: 'alpha' })
    const { unmount } = mount(<AssistantSetupCard />)
    fireEvent.click(screen.getByTestId('assistant-setup-dismiss'))
    unmount()
    // A reload: the in-memory state is gone, the browser copy is read back.
    expect(localStorage.getItem('pypsa.assistantSetupCardDismissed.alpha')).toBe('1')
    useHubDesignStore.setState({ setupCardDismissedFor: [] })
    mount(<AssistantSetupCard />)
    expect(screen.queryByTestId('assistant-setup-card')).toBeNull()
    cleanup()
    useUIStore.setState({ currentProject: 'beta' })
    mount(<AssistantSetupCard />)
    expect(screen.getByTestId('assistant-setup-card')).toBeTruthy()
  })

  it('disables "Let the assistant do this" and says why', () => {
    readiness.ready = false
    mount(<DelegateButton testId="d" text="do it" />)
    const b = screen.getByTestId('d') as HTMLButtonElement
    expect(b.disabled).toBe(true)
    expect(b.title).toBe(NO_ASSISTANT)
  })

  it.each([true, undefined])('ready=%s: no card, and the button works', ready => {
    readiness.ready = ready
    mount(<><AssistantSetupCard /><DelegateButton testId="d" text="do it" /></>)
    expect(screen.queryByTestId('assistant-setup-card')).toBeNull()
    expect((screen.getByTestId('d') as HTMLButtonElement).disabled).toBe(false)
  })
})
