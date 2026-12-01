// UX M8 (U3; assessment G-1): Guided without a usable assistant. One card,
// in the centre, once: the cards work by hand, and "Set up the assistant"
// opens the assistant panel, whose greeting carries the key form. Renders
// nothing while readiness is unknown or the assistant is ready, and nothing
// once dismissed for the project (kept in the browser: UM08-CHROME-1), and nothing
// on a later section visit in the same session.
import { useEffect, useState } from 'react'
import { Sparkles, X } from 'lucide-react'
import { ASSISTANT_OFF_FOR_MEMBER } from '../../../components/assistantOffMessage'
import { useSuperAdminState } from '../../../auth/AuthProvider'
import { useChatReadiness } from '../../../hooks/useChatProfiles'
import { useUIStore } from '../../../store/uiStore'
import { readSetupCardDismissed, useHubDesignStore } from '../hubDesignStore'

const SEEN_KEY = 'pypsa.assistantSetupCardSeen'
/** The banner is for the first section the session shows it in (UI-COHESION-1 F7): a later visit to another
 *  section finds it gone. Unreadable storage reads as not seen. */
function seenThisSession(project: string | null): boolean {
  try { return sessionStorage.getItem(`${SEEN_KEY}.${project ?? ''}`) === '1' } catch { return false }
}

export function AssistantSetupCard() {
  // Read once on mount: this instance keeps showing; the next mount (another section) does not.
  const { ready } = useChatReadiness()
  // Same rule as the backend's `_require_super_admin`: only a super-admin can set the key.
  const role = useSuperAdminState()
  const canSetKey = role === 'yes'
  const project = useUIStore(s => s.currentProject)
  const [hiddenThisVisit] = useState(() => seenThisSession(project))
  const dismissed = useHubDesignStore(s => s.setupCardDismissedFor.includes(project ?? '')) || readSetupCardDismissed(project)
  const visible = ready === false && !dismissed && role !== 'unknown' && !hiddenThisVisit
  useEffect(() => {
    if (!visible) return
    try { sessionStorage.setItem(`${SEEN_KEY}.${project ?? ''}`, '1') } catch { /* not remembered */ }
  }, [visible, project])
  if (!visible) return null
  return (
    <div data-testid="assistant-setup-card"
      className={canSetKey
        ? 'flex flex-wrap items-center gap-3 rounded-lg border border-border bg-bg-2 px-4 py-3 text-[12px]'
        : 'flex items-center gap-2 px-1 py-1 text-[11px] text-muted'}>
      <span className={canSetKey ? 'flex-1 min-w-[16rem] text-text' : 'flex-1'}>
        {canSetKey
          ? 'Every step below works by hand. To let the assistant do steps for you, set it up once with an API key.'
          : `Every step below works by hand. ${ASSISTANT_OFF_FOR_MEMBER}`}
      </span>
      {canSetKey && <button type="button" data-testid="assistant-setup-open"
        onClick={() => useUIStore.getState().setAssistantDockOpen(true)}
        className="inline-flex items-center gap-1 rounded border border-accent/60 px-2 py-1 text-[11px] text-accent hover:bg-accent/10">
        <Sparkles size={12} /> Set up the assistant
      </button>}
      <button type="button" data-testid="assistant-setup-dismiss" aria-label="Dismiss" title="Dismiss. You can set up the assistant later from its button at the right edge."
        onClick={() => {
          useHubDesignStore.getState().dismissSetupCard(project)
          // The card unmounts; keep keyboard focus nearby: the guide button, else the dock rail.
          const next = document.querySelector<HTMLElement>('[data-testid="hub-guide-button"]')
            ?? document.querySelector<HTMLElement>('[data-testid="companion-live"]')
          next?.focus()
        }}
        className="rounded p-1 text-muted hover:text-text">
        <X size={13} />
      </button>
    </div>
  )
}
