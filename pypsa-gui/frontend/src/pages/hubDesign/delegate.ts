// How the hub-design cards hand work to the assistant (guided-mode spec §5.7).
//
// `ask(text)` opens the dock with the text in the composer — shown, not sent
// (the P22 behaviour). `delegate(text)` is the "Let the assistant do this"
// path — the user's own click, so it SENDS (P25, §6.1): the request is queued
// and ChatPanel sends it as a typed message once no turn is streaming and no
// confirmation card waits. Every write still goes through that card.
import type { EhArchetype, EhReviewFinding } from '../../api/simulation'
import { useChatStore } from '../../store/chatStore'
import { useUIStore, type UiMode } from '../../store/uiStore'
import type { HubStep } from './hubDesignStore'
import { plainWords } from './plainWords'
import { plainNameOf } from '../../catalogue/displayPlainNames'
import { BESS_ROLES, bessRoleLabel, ehRoleLabel } from '../../plainNames'

export function ask(text: string): void {
  useUIStore.getState().setAssistantDockOpen(true)
  useChatStore.getState().seedComposer(text)
}

/** `label`: what the transcript shows instead of the sent text (P25 gate
 *  B2). `group`: the requests of one click — a denial drops the rest. */
export function delegate(text: string, opts?: { label?: string; group?: string }): void {
  useChatStore.getState().sendRequest(text, { source: 'hub-design', ...opts })
}

/** Button titles. Ask sends nothing; Delegate sends, without attachments
 *  (§6.1). What confirms depends on the mode (P25 gate B1): in Guided every
 *  change shows a confirmation card; in Expert runs and deletions do and
 *  edits apply directly. */
export const ASK_TITLE =
  'Opens the assistant with a question prefilled: nothing is sent until you press Send.'
const DELEGATE_LEAD =
  'Sends this request to the assistant: your attached files are not included. '
export function delegateTitle(mode: UiMode): string {
  return DELEGATE_LEAD + (mode === 'guided'
    ? 'Nothing changes until you confirm it.'
    : 'Runs and deletions ask you to confirm; in Expert mode, edits apply without a confirmation card.')
}

export type SiteFix = 'grid' | 'critical' | 'strength' | 'outage' | 'bess_role'

/** A field's plain name, the catalogue's word (RAW-NAMES-1): the request shows in
 *  the transcript as the user's message, and the assistant maps it back. */
const field = (cls: string, key: string): string => plainNameOf(cls, key) ?? key

/** Site-card fix requests (§5.7). */
export function siteFixText(kind: SiteFix, n = 0): string {
  switch (kind) {
    case 'grid':
      return `On the Site card, the grid connection is missing. Run suggest_eh_setup, then tag the import Link with the ${field('Link', 'eh_role')} ${ehRoleLabel('grid_import')} and mark the grid-side bus as the ${field('Bus', 'eh_poc')}, explaining each choice before the confirmation.`
    case 'critical':
      return `On the Site card, no critical load is tagged. Propose which buses must stay on (${field('Bus', 'eh_critical')}) and tag them after I confirm.`
    case 'strength':
      return `On the Site card, grid-strength data is missing. Ask me for the short-circuit level (MVA) at the point of connection and set it as that bus's ${field('Bus', 'eh_sk_mva')} after I confirm.`
    case 'outage':
      return `On the Site card, ${n} units have no outage data. List them and ask me for outage rate and repair time per unit, then set their ${field('Generator', 'outage_rate_value')} and ${field('Generator', 'mttr_hours')} after I confirm.`
    case 'bess_role':
      return `On the Site card, ${n} ${n === 1 ? 'battery has' : 'batteries have'} no ${field('StorageUnit', 'eh_bess_role').toLowerCase()}. List ${n === 1 ? 'it' : 'them'} and propose one for each, in these words: ${BESS_ROLES.filter(r => r).map(bessRoleLabel).join('; ')}. Explain each choice, show the proposed roles in the same words, and set them after I confirm.`
  }
}

export const VOLL_TEXT = 'Set VOLL to 5000 €/MWh so the study can price shortfall.'

/** "Let the assistant do this" on a finding, one message per action (§5.7):
 *  the queue sends them one after the other. The sentence "Run the tool …
 *  with exactly these arguments: {…}" is what the smoke's stub model parses
 *  (§6.6) — change the two together. */
export function actionTexts(f: EhReviewFinding): string[] {
  return (f.actions ?? []).map(a =>
    `Apply this recommendation from the study review: "${f.title}". Run the tool ${a.tool} with exactly these arguments: ${JSON.stringify(a.args)}. Say in one sentence what will change, then proceed to the confirmation.`)
}

/** The transcript's label for a finding's request (the sent text stays in
 *  a collapsed Details — P25 gate B2). */
export function actionLabel(f: EhReviewFinding): string {
  return `Apply this recommendation: ${plainWords(f.title)}`
}

/** The first action's message; null when the finding has no action. */
export function actionText(f: EhReviewFinding): string | null {
  return actionTexts(f)[0] ?? null
}

export function askText(f: EhReviewFinding): string {
  return `Explain in plain language: "${f.title}". Evidence: ${JSON.stringify(f.evidence)}. What are my options?`
}

export function stressScenarioText(context: string): string {
  return `Add a stress scenario to this project's registry for ${context}; read the current registry first and send the whole list back with put_stress_scenarios.`
}

const STEP_NAME: Record<HubStep, string> = {
  start: 'Start', site: 'Site', goal: 'Goal', results: 'Results', improve: 'Improve',
}

/** The question each card's "Ask" footer carries. The catalogue's `hub_*`
 *  entries are hover statements (P24-BE gate N5), so the questions live here. */
export const STEP_QUESTION: Record<HubStep, string> = {
  start: 'Which one fits my situation?',
  site: 'What is missing?',
  goal: 'What goal suits my site?',
  results: 'What does this mean for me?',
  improve: 'What should I do first?',
}

/** Short site-type words for sentences ("a weak-grid site"). */
export const ARCHETYPE_SHORT: Record<EhArchetype, string> = {
  strong_grid: 'strong-grid', weak_flexible: 'weak-grid', off_grid: 'off-grid',
}

export function footerAskText(step: HubStep): string {
  return `I am on the ${STEP_NAME[step]} card of the hub design. ${STEP_QUESTION[step]}`
}

export function footerDelegateText(step: HubStep, archetype: EhArchetype): string {
  switch (step) {
    case 'start':
      return `Pick the template that best fits a ${ARCHETYPE_SHORT[archetype]} site and create the project.`
    case 'site':
      return 'Review the Site card for this network and fix every gap you can, one confirmation at a time.'
    case 'goal':
      return 'Run the Energy Hub study with the recommended settings for this project.'
    case 'results':
      return 'Summarise the study results for a non-specialist and tell me the single most important next step.'
    case 'improve':
      return 'Apply the highest-severity recommendation from review_eh_study, one confirmation at a time, then review again.'
  }
}
