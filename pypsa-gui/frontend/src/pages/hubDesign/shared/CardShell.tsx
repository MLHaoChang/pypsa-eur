// One hub-design step card (guided-mode spec §5.1): a title, the step's
// plain-language intro from the catalogue, at most three decisions, and a
// footer with "Ask about this" and "Let the assistant do this" (§5.7).
import type { ReactNode } from 'react'
import { ArrowRight, MessageCircleQuestion, Sparkles } from 'lucide-react'
import {
  ASK_TITLE, ask, delegate, delegateTitle, footerAskText, footerDelegateText,
} from '../delegate'
import type { HubStep } from '../hubDesignStore'
import { useHubDesignStore } from '../hubDesignStore'
import { useUIStore } from '../../../store/uiStore'
import { useTerm } from './Term'
import { LIVE_STUDY_EDIT, useLiveStudyRunning } from '../../../hooks/useLiveStudyRunning'
import { useChatReadiness } from '../../../hooks/useChatProfiles'
import { useReliabilityGoal } from '../../../hooks/useReliabilityGoal'

/** UX M8 (U3): why "Let the assistant do this" is off without a usable
 *  assistant. The cards still work by hand; the setup is offered once,
 *  centrally (`AssistantSetupCard`). */
export const NO_ASSISTANT =
  'The assistant is not set up yet: add an API key in the assistant panel. Everything on this card also works by hand.'

const INTRO_KEY = {
  start: 'hub_start', site: 'hub_site', goal: 'hub_goal', results: 'hub_results',
  improve: 'hub_improve',
} as const

export function AskButton({ testId, text, label = 'Ask about this' }: {
  testId: string; text: string; label?: string
}) {
  return (
    <button type="button" data-testid={testId} onClick={() => ask(text)} title={ASK_TITLE}
      className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[11px] text-muted hover:border-accent hover:text-accent">
      <MessageCircleQuestion size={12} /> {label}
    </button>
  )
}

/** Sends `text` — or each of several texts, in order, as one group — to the
 *  assistant. `display` is what the transcript shows for each (P25 gate B2). */
export function DelegateButton({ testId, text, display, label = 'Let the assistant do this',
  disabled = false, disabledTitle, hideWithoutAssistant = false }: {
  testId: string; text: string | readonly string[]; display?: string | readonly string[]
  label?: string
  /** Render nothing, not a disabled button, when no assistant is set up (coherence 07). */
  hideWithoutAssistant?: boolean
  /** A1-FE: e.g. while a risk check re-solves the live network. */
  disabled?: boolean; disabledTitle?: string
}) {
  const mode = useUIStore(s => s.uiMode)
  // `false` only when the chat says so; unknown (`undefined`) leaves it on.
  const noAssistant = useChatReadiness().ready === false
  const send = () => {
    const texts = typeof text === 'string' ? [text] : text
    const labels = typeof display === 'string' ? [display] : display ?? []
    const group = texts.length > 1
      ? globalThis.crypto?.randomUUID?.() ?? String(Date.now() + Math.random())
      : undefined
    texts.forEach((t, i) => delegate(t, {
      ...(labels[i] ? { label: labels[i] } : {}), ...(group ? { group } : {}) }))
  }
  if (noAssistant && hideWithoutAssistant) return null
  return (
    <button type="button" data-testid={testId} onClick={send} disabled={disabled || noAssistant}
      title={noAssistant ? NO_ASSISTANT : disabled && disabledTitle ? disabledTitle : delegateTitle(mode)}
      className="inline-flex items-center gap-1 px-2 py-1 border border-accent/60 rounded text-[11px] text-accent hover:bg-accent/10 disabled:opacity-50 disabled:hover:bg-transparent">
      <Sparkles size={12} /> {label}
    </button>
  )
}

const EDIT_STEPS = new Set<HubStep>(['site', 'goal', 'improve'])

const STEP_NAME: Record<HubStep, string> = {
  start: 'Start', site: 'Site', goal: 'Goal', results: 'Results', improve: 'Improve',
}

/** `next`: a forward button to that step (P26 walkthrough — the rail alone
 *  did not tell a first-time user where to go after reading a card). It is a
 *  manual move, like a rail click. */
export function CardShell({ step, testId, title, next, intro: introOverride, children }: {
  step: HubStep
  testId: string
  title: string
  next?: HubStep
  /** The card's own intro where the step's usual one does not apply (a plant with no load). */
  intro?: string
  children: ReactNode
}) {
  const stepIntro = useTerm(INTRO_KEY[step])
  const intro = introOverride ?? stepIntro
  const { archetype } = useReliabilityGoal()
  const setStep = useHubDesignStore(s => s.setStep)
  // A1-FE: the steps whose footer request edits the network (Site fixes the
  // gaps, Improve applies a recommendation) and Goal (its VOLL fix) wait
  // while a risk check re-solves the live network; the note says why.
  const edits = EDIT_STEPS.has(step)
  const liveStudy = useLiveStudyRunning(edits)
  const footerEdits = step === 'site' || step === 'improve'
  return (
    <section data-testid={testId}
      className="flex flex-col gap-4 rounded-lg border border-border bg-panel p-5">
      <header className="flex flex-col gap-1">
        <h2 className="text-[15px] font-semibold text-text">{title}</h2>
        <p className="text-[12px] text-muted leading-relaxed">{intro}</p>
      </header>
      <div className="flex flex-col gap-4">{children}</div>
      {liveStudy && (
        <p data-testid="hub-live-study-note" className="text-[12px] text-warn">{LIVE_STUDY_EDIT}</p>
      )}
      <footer className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
        <AskButton testId={`hub-ask-${step}`} text={footerAskText(step)} />
        <DelegateButton testId={`hub-delegate-${step}`} text={footerDelegateText(step, archetype)}
          disabled={footerEdits && liveStudy} disabledTitle={LIVE_STUDY_EDIT} />
        {next && (
          <button type="button" data-testid={`hub-next-${step}`}
            onClick={() => setStep(next, { user: true })}
            className="ml-auto inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] text-text hover:border-accent hover:text-accent">
            Next: {STEP_NAME[next]} <ArrowRight size={12} />
          </button>
        )}
      </footer>
    </section>
  )
}
