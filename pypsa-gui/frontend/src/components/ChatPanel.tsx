import { navigationEpoch, manualNavigation } from '../utils/navigationEpoch'
import AssistantResultCard, { SCENE_APPLY_OUTCOME_UNKNOWN, SCENE_UNKNOWN_KEY } from './AssistantResultCard'
import { TOOL_OUTCOME_DENIED_DETAIL_WORDS, TOOL_OUTCOME_TITLES } from './activityWords'
import { ChangeSetReceiptCard, changeSetItemLabel, changeSetOf, changeSetReceiptOf, changeSetReceiptText,
  settledChangeSet } from './ChangeSetCard'
import EnvelopeSection, { type EnvelopeVerdict } from './runMonitor/EnvelopeSection'
import { runUnderReview } from './runMonitor/planReview'
import { UNATTENDED_BLOCK_WORDS } from './runMonitor/runWords'
import DictationControls from './DictationControls'
import { createPortal } from 'react-dom'
/**
 * Phase 3 chatbot integration v6 — ChatPanel.
 *
 * UI shell for the chat assistant. Mounted unconditionally inside
 * `AssistantDock` (its own column beside the main area, hidden with CSS when
 * collapsed) — NOT in the SlidePanel slot it used to occupy as kind='chat'.
 * That move is the fix for "it switches to the results panel, but the chat
 * disappears": `activeSlidePanel` holds one value, so as a slide panel the
 * assistant was mutually exclusive with every view it exists to explain. The
 * panel owns:
 *   * message list (assistant token deltas accumulate into one assistant
 *     bubble until a tool_request / tool_result lands)
 *   * confirmation card (renders when chatStore.pending is set; carries a
 *     live countdown and approve/deny buttons that POST /confirm)
 *   * usage meter (exact token counts from session usage_acc — no currency
 *     estimate; see the note in chatStore.ts for why that was removed)
 *   * project_exists / descendants_exist UX paths (v4-MAJOR-1 / v4-MINOR-1)
 *   * connection-lost toast (M8)
 *
 * Cleanup discipline (CLAUDE.md SSE pattern):
 *   * Every useEffect that opens a stream returns a cleanup that calls the
 *     stream's cancel function.
 *   * Confirmation card countdown timer is tracked via a ref so a re-render
 *     never leaks a setInterval.
 */
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { acknowledgeMountedView, type NavigationAcknowledgement } from '../utils/verifiedNavigation'
import { isSite3dNavigate, Site3dOpenHeader, Site3dOpenLine, type Site3dOpenState } from '../site3d/site3dOpen'
import { CheckedEvidenceCard } from './CheckedEvidenceCard'
import { CheckedChart } from './CheckedChart'
import { CheckedAnswerControl } from './CheckedAnswerControl'
import ChatAccess, { openChatAccess } from './ChatAccess'
import { SourceGapFollowupCard } from './SourceGapFollowupCard'
import type { HarnessTurn, SourceGapDraft } from '../store/chatStore'
import { shortMcpToolName } from '../api/mcpSettings'
import { CHECKED_ANSWERS_QUERY_KEY, getCheckedAnswerCapabilities } from '../api/reliability'
import toast from 'react-hot-toast'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

import {
  createChatStream,
  createResumableProgressStream,
  postChatProgressStop,
  getChatHistory,
  postChatAbort,
  postChatConfirm,
  type ChatFrame,
  type InterruptedTurn,
} from '../api/chat'
import { useChatProfiles, useChatReadiness, CHAT_PROFILES_QUERY_KEY } from '../hooks/useChatProfiles'
import { applyUiNavigate, navigationAnnouncement } from './uiNavigate'
import { nk } from '../utils/queryKeys'
import { mismatchSentence } from '../utils/projectMismatch'
import { invalidateNetworkQueries, moveProjectLock } from '../utils/projectActions'
import { invalidateAssetQueries, isMutatingTier } from '../utils/assetWrite'
import { parseApproval, verifyApprovedText, type ApprovedAnswerFrame } from '../utils/answerAssurance'
import {
  deleteUpload,
  getUploadBlobUrl,
  listUploads,
  uploadFile,
  UploadError,
  type UploadMeta,
} from '../api/uploads'
import { useChatStore, type ChatMessage, type UploadMetaUI } from '../store/chatStore'
import ApiKeySetup from './ApiKeySetup'
import ChatLaunchGreeting from './ChatLaunchGreeting'
import { buildUiContext } from '../utils/uiContext'
import { plainWords } from '../pages/hubDesign/plainWords'
import { getWorkflowMenu, postChatGoal, postChatRewind, type ChoiceRequestFrame, type GoalState, type PlanContinuation, type WorkflowContext, type WorkflowMenu, type WorkflowState } from '../api/chat'
import { CONTINUATION_MESSAGE, continuationMarker, usePlanContinuation } from '../hooks/usePlanContinuation'
import type { ContinuationLine } from './AssistantResultCard'
import { WorkbookDownloadCard } from './workbook/WorkbookChatCard'
import { LiveFetchResultSlot } from './LiveFetchCards'
import * as speechOut from '../utils/speechOut'
import { useUIStore, type UiMode } from '../store/uiStore'
import { PROJECT_REPLACED, RELOAD_NEEDED } from '../utils/projectReplaced'
import type { resultsEvidenceApi } from '../api/resultsEvidence'
import { networkApi } from '../api/network'
import { useIsCoarsePointer } from '../hooks/useIsCoarsePointer'
import { useSpeechToText } from '../hooks/useSpeechToText'
import { useIsSuperAdmin } from '../auth/AuthProvider'
import { isNearBottom } from '../utils/chatUi'
import { insertAtCursor } from '../utils/speechToText'
import ChatMarkdown from './ChatMarkdown'
import { ANSWER_NOT_CHECKED } from './CompanionOutcome'
import { UploadProgressToast } from './UploadProgressToast'
import { ConfirmationCard } from './ConfirmationCard'
import ExternalAgentStrip from './ExternalAgentStrip'
import {
  type CurrentToolOutcome, type ToolOutcomeMark, currentToolOutcome, outcomeClock, refusalDetail, toolOutcomeLine, toolOutcomeOf, toolOutcomeWords,
} from './toolOutcome'
import MemorySettledLine, { isMemoryRow, memorySettledAt } from './memory/MemorySettledLine'
import { approvedChatHref } from '../utils/chatLinks'
import { ChatAnnouncer } from './ChatAnnouncer'
import { useChatAnnouncer } from '../store/chatAnnouncer'
import { useRunChatLine } from './runStatus/runChatLine'
import { RunEstimateLine } from './runStatus/RunEstimateLine'
export { guidedCardSummary } from './ConfirmationCard'

// Phase D — extensions accepted by the file picker / drag-drop overlay.
// Matches the upload_service.ALLOWED_MIME_TYPES allowlist.
export const UPLOAD_ACCEPT = '.xlsx,.xls,.csv,.nc,.zip,.m,.pdf,.png,.jpg,.jpeg,.webp,.gif,.docx,.geojson,.kml'
const UPLOAD_MAX_BYTES = 25 * 1024 * 1024

// F2 — every localStorage touch in this panel is a UI PREFERENCE: a dismissed
// touch hint, a drag-resized prompt height, and two opt-in flags. Losing any of
// it costs the user nothing they would notice; taking the panel down for it
// costs them the whole assistant.
//
// Both failure modes are real and neither is exotic. Reading the
// `window.localStorage` PROPERTY throws `SecurityError` outright when the
// browser is configured to block site data — the throw is on the property
// access, before any method is called, which is why the guard has to wrap the
// access and not just the call. `setItem` separately throws
// `QuotaExceededError` in Safari Private Browsing and when the origin's quota
// is full.
//
// Two of the four reads run inside `useState` initializers, so an unguarded
// throw happens DURING render: React unwinds the whole subtree and the user
// gets a blank chat pane rather than a forgotten preference. That is the defect
// being fixed here, not the lost setting.
//
// The rest of the codebase (topologyLayoutStore.ts, selectionMemory.ts and ~7
// others) already inlines try/catch at each site. These two helpers are the
// same discipline factored out because this one file has ten sites.
function readPref(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function writePref(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Private mode, blocked site data, or a full quota. The panel keeps
    // working; it just forgets this preference on the next load.
  }
}

function _frame_data<T = Record<string, unknown>>(f: ChatFrame): T {
  return f.data as T
}


interface SessionInitFrame {
  session_id: string
  model?: string
  // Task 13 — which profile actually resolved this turn. Display-only: the
  // store's `profileId` selector is never PINNED from this frame — it stays
  // `null` ("follow the server's active profile") unless the user picks one
  // explicitly, or a request sent while `profileId === null` would start
  // reasserting whatever the server last resolved instead of tracking future
  // admin changes / A8 fallbacks.
  profile_id?: string
  profile_label?: string
  turn_id?: string
  assurance?: { version: number; mode: string; state: string }
}

interface TokenFrame {
  delta: string
}

interface ModelFallbackFrame {
  from_model: string
  to_model: string
  reason: string
  profile_id?: string
}

interface ThinkingFrame {
  delta: string
}

interface ToolPendingFrame {
  tool_use_id: string
  tool_name: string
  args: Record<string, unknown>
  safety_tier: string
  confirmation_token: string
  ttl_seconds: number
  edit_card?: unknown
  sweep_card?: unknown
  repeat_card?: unknown
  workbook_card?: unknown
  step_card?: unknown
  fetch_card?: unknown
  change_set?: unknown
  open_project?: string | null
  external?: { server: string }
}

// P26 (coordinator item 6): after a Deny, Guided shows one plain line. The
// backend's `confirmation_denied` error line is hidden (the "denied: <tool>"
// line says the same thing) and the raw "denied: <tool>" goes under Details.
// Render-only: the transcript keeps the raw lines, and Expert shows them.
const DENIED_LINE = /^denied: \S+$/
const DENIED_ERROR_LINE = /^✗ \S+ — confirmation_denied\b/

// P29 (B1, deferred spec §4.1): the progress lines in words. `phrase(X)` is
// this table's entry, else "use <tool name in words>". Render-only, like
// the declined line above: the transcript keeps `… preparing X`, `→ X`,
// `✓ X` and `✗ X — kind: message`, and Expert shows them.
//
// P29 gate B1-1: a tool that only STARTS background work returns at once
// (e.g. run_fmea_sweep: "returns {status:'running'} immediately"), so its ✓
// line means "started". Its phrase says "start …", so "Done: start the
// reliability study" stays true while the study runs.
const GUIDED_TOOL_PHRASE: Record<string, string> = {
  update_component: 'change a setting',
  // UX 36 → pvr 10: the fallback read "use set report template".
  set_report_template: 'choose the report template',
  suggest_eh_setup: 'look at how the site is set up',
  get_adequacy_results: 'read the study results',
  list_components: 'list what is in the network',
  update_solver_config: 'change a study setting',
  put_stress_scenarios: 'save the stress scenarios',
  // Start-only tools (their schema description begins "Start …", or they
  // hand the work to a queue / a worker).
  run_eh_study: 'start the reliability study',
  run_fmea_sweep: 'start the equipment-failure check',
  // LC-17: creates the cases, then queues their solves in the background.
  run_sensitivity_sweep: 'start the sensitivity cases',
  run_simulation: 'start a solve',
  run_ac_pf_stage: 'start the power-flow check',
  wait_for_job: 'wait for the job to finish',
  abort_simulation: 'stop the running job',
  run_frontier_study: 'start the cost-versus-reliability study',
  run_mc_study: 'start the random-outage reliability study',
  run_coupling_loop: 'start the planning loop that adjusts the shortfall limit',
  run_margin_loop: 'start the planning loop that adds backup capacity',
  gridspine_run_pipeline: 'start the planning and dynamics study',
  // campus island I7: the frequency-cut loop runs in the background (poll campus_island_cuts)
  campus_apply_island_cuts: 'start applying the frequency cuts',
  campus_island_cuts: 'read the frequency cuts',
  campus_start_milp: 'start the joint optimisation of the campus study',
  campus_new_grid_code_draft: 'start a blank grid-code draft',
  reset_network: 'start a new, empty network',
  solve_queue_enqueue: 'add the project to the solve queue',
  abort_adequacy_study: 'ask the running study to stop',
  // The finance engine runs in the background (poll get_investment_case).
  run_investment_case: 'start the investment case',
  // The business case runs in the background too (poll get_business_case).
  run_business_case: 'start the business case',
  // DC 01a: the front runs in the background (poll get_multi_objective_front).
  run_multi_objective_front: 'start the cost, reliability and CO₂ front',
  abort_multi_objective_front: 'ask the cost, reliability and CO₂ front to stop',
  get_multi_objective_front: 'read the cost, reliability and CO₂ front',
  // The activity line sees the tool name only; the card title carries "#3".
  apply_front_point: 'use a design from the cost, reliability and CO₂ front',
  // The decision study (U3): the run and the tornado start in the background
  // (poll get_study_findings); the others answer at once.
  start_decision_study: 'create the decision study',
  set_study_parameter: 'change an assumption of the study',
  run_decision_study: 'start the decision study run',
  get_study_findings: 'read the study result',
  explain_verdict: 'explain the verdict',
  generate_study_report: 'write the decision report',
  // The chat harness's workflow tools (issue 06): start_workflow puts the
  // session on a step; the other two move or clear it. None runs anything.
  start_workflow: 'start the workflow',
  advance_workflow: 'move the workflow to its next step',
  end_workflow: 'leave the workflow',
  // The goal tools (issue 17) change only the session's goal.
  set_goal: 'set a goal to work toward',
  pause_goal: 'pause the goal',
  complete_goal: 'mark the goal reached',
  // Report jobs run in the background (poll get_report_status).
  generate_report: 'start writing the project report',
  regenerate_report_section: 'start rewriting one section of the report',
  abort_report_generation: 'ask the report writing to stop',
  // Issue 04 S2: the component writes whose lines carry a read-back outcome.
  bulk_update_components: 'update components',
  batch_create_components: 'add components',
  delete_component: 'delete a component',
  batch_delete_components: 'delete components',
  undo_last: 'undo the last change',
  // Issue 04 S3: network files whose lines carry a read-back outcome.
  import_network_nc: 'import a NetCDF network',
  import_csv_bundle: 'import a CSV network bundle',
  import_excel: 'import an Excel network',
  import_matpower: 'import a MATPOWER case',
  import_uploaded_network: 'import an uploaded network',
  export_network_nc: 'export the network as NetCDF',
  export_csv_bundle: 'export the network as a CSV bundle',
  export_excel: 'export the network as Excel',
  export_matpower: 'export the network as a MATPOWER case',
}
export function guidedToolPhrase(tool: string): string {
  return Object.prototype.hasOwnProperty.call(GUIDED_TOOL_PHRASE, tool)
    ? GUIDED_TOOL_PHRASE[tool]
    : `use ${shortMcpToolName(tool).replace(/_/g, ' ')}`
}
const PREPARING_LINE = /^… preparing \S+$/
const REQUEST_LINE = /^→ (\S+)$/
const RESULT_LINE = /^✓ (\S+)$/
// `✗ X`, `✗ X — kind` or `✗ X — kind: message` (ChatPanel's tool_error line).
const REBOUND_LINE = /^🔀 active project: .* → (.+)$/
const ERROR_LINE = /^✗ (\S+)(?: — [^:\s]+(?:: ([\s\S]*))?)?$/

/**
 * pvr 10 (UX #1213, UX 37): a refusal whose kind has fixed words is stored as
 * `✗ <tool> — <words>`, never the kind. Guided reads "Did not run: <plain tool label>
 * — <words>" as its Done line reads "Done: <label>" ("Not run" alone is the study
 * label, ruling (aa)); Expert reads "<tool> (not run) — <words>" as its outcome line
 * reads "<tool> (done)" (UX 37). Null for any other line.
 */
export function notRunToolLine(content: string, guided: boolean): { lead: string; words: string } | null {
  const m = /^✗ (\S+) — ([\s\S]+)$/.exec(content)
  if (!m || !Object.values(TOOL_OUTCOME_DENIED_DETAIL_WORDS).includes(m[2])) return null
  return { lead: guided ? `Did not run: ${guidedToolPhrase(m[1])}` : `${m[1]} (not run)`, words: m[2] }
}

// A tool call whose outcome line has arrived (✓, ✗ or "denied:"): in Guided
// its "Working: …" line gives way to that outcome, so a finished or declined
// call never keeps saying it is working. Cached per messages array.
const _settledCache = new WeakMap<readonly unknown[], Set<string>>()
export function guidedSettledToolIds(
  messages: ReadonlyArray<{ role: string; content: string; tool_use_id?: string; tool_name?: string; tool_result?: unknown }>,
): Set<string> {
  const hit = _settledCache.get(messages)
  if (hit) return hit
  const out = new Set<string>()
  for (const m of messages) {
    if (m.role === 'tool' && m.tool_use_id
      && (/^(✓ |✗ |denied: )/.test(m.content) || toolOutcomeOf(m.tool_result, m.tool_name))) out.add(m.tool_use_id)
  }
  _settledCache.set(messages, out)
  return out
}

/** Issue 04 (S1b): Guided words for a job tool line with an `_outcome`. */
function guidedOutcomeLine(tool: string, now: CurrentToolOutcome): GuidedToolLine {
  const word = now.mark.word.charAt(0).toUpperCase() + now.mark.word.slice(1)
  const asOf = now.mark.inFlight ? `, as of ${outcomeClock(now.ts)}`
    : now.why ? ` (${now.why})` : now.count ? ` (${now.count.text} ${now.count.verb} · ${now.count.rest} not ${now.count.verb})` : ''
  return { hidden: false, label: `${word}: ${guidedToolPhrase(tool)}${asOf}` }
}

/** The outcome mark; the word beside it carries the meaning, so the glyph is hidden from readers. */
function OutcomeGlyph({ mark }: { mark: ToolOutcomeMark }) {
  const tone = mark.tone === 'warn' ? 'text-warn' : mark.tone === 'muted' ? 'text-muted' : 'text-text'
  return <span aria-hidden="true" className={`${tone} mr-1`} data-testid="chat-tool-glyph" data-outcome={mark.outcome}>{mark.glyph}</span>
}

export type GuidedToolLine =
  | { hidden: true }
  | { hidden: false; label: string | null; message?: string | null }

export function guidedToolLine(content: string): GuidedToolLine {
  if (DENIED_ERROR_LINE.test(content)) return { hidden: true }
  if (DENIED_LINE.test(content)) return { hidden: false, label: 'You declined. Nothing was changed.' }
  if (PREPARING_LINE.test(content)) return { hidden: true }
  let m = REQUEST_LINE.exec(content)
  if (m) return { hidden: false, label: `Working: ${guidedToolPhrase(m[1])}…` }
  m = RESULT_LINE.exec(content)
  if (m) return { hidden: false, label: `Done: ${guidedToolPhrase(m[1])}` }
  // The rebound line (`project_rebound`) carries a raw arrow too.
  m = REBOUND_LINE.exec(content)
  if (m) {
    return { hidden: false, label: m[1] === '(unbound)'
      ? 'The assistant replaced the network; it is not saved to a project yet.'
      : `The assistant is now working in the project ${m[1]}.` }
  }
  m = ERROR_LINE.exec(content)
  if (m) {
    const message = m[2]?.trim() || null
    return { hidden: false, label: `Could not: ${guidedToolPhrase(m[1])}`, message }
  }
  return { hidden: false, label: null }
}

interface ToolProgressFrame {
  tool_use_id: string
  line: string
  kind: string
}

interface ToolErrorFrame {
  tool_use_id?: string
  tool_name?: string
  error_kind: string
  message: string
  /** Issue 04 S4a: a refusal before any effect carries `{outcome: 'denied', reason}`. */
  _outcome?: unknown
}

interface TurnDoneFrame {
  answer_id?: string
  usage?: {
    input_tokens?: number
    output_tokens?: number
    cache_read_tokens?: number
    reported?: boolean
    cache_create_tokens?: number
  }
}

function UsageMeter() {
  const usage = useChatStore((s) => s.usage)
  // W-3 (ADR-0001) — an endpoint that never reported usage is UNKNOWN, not
  // zero. `stream_options.include_usage` is a request, not a guarantee, and
  // an OpenAI-compatible server may simply omit the chunk; rendering the
  // zero-initialised totals would state a measurement nobody made, and would
  // read identically to a session that genuinely used nothing.
  if (!usage.reported) {
    return (
      <span
        className="font-mono text-[10px] text-muted truncate min-w-0"
        data-testid="chat-usage-meter"
        data-usage-available="false"
        title="This model endpoint did not report token usage for this session."
      >
        tokens n/a
      </span>
    )
  }
  return (
    <span
      className="font-mono text-[10px] text-muted truncate min-w-0"
      data-testid="chat-usage-meter"
      data-usage-available="true"
      title="Tokens this session: input / output / read from cache"
    >
      {usage.input_tokens.toLocaleString()} in / {usage.output_tokens.toLocaleString()} out
      {' · '}{usage.cache_read_tokens.toLocaleString()} cached
    </span>
  )
}

/**
 * The workflow strip (chat harness issue 06): which workflow and step the
 * session is on, from the `workflow_state` frame and `/chat/history`.
 * "Leave" asks the assistant to end it (the assistant calls end_workflow);
 * nothing here changes server state directly.
 */
export function WorkflowStrip() {
  const workflow = useChatStore((s) => s.workflow)
  const sendRequest = useChatStore((s) => s.sendRequest)
  if (!workflow) return null
  return (
    <div
      className="mx-3 mt-2 px-2.5 py-1.5 text-[11px] rounded border border-accent/40 bg-accent/5 flex items-center gap-2"
      data-testid="chat-workflow-strip"
    >
      <span className="text-muted">Workflow</span>
      <span className="text-text font-medium" data-testid="chat-workflow-title">{workflow.title}</span>
      <span className="text-muted">·</span>
      <span className="text-text" data-testid="chat-workflow-step">
        step {workflow.step_index} of {workflow.step_count}: {workflow.step_title}
      </span>
      <button
        type="button"
        className="ml-auto px-1.5 py-0.5 rounded border border-border text-muted hover:text-text hover:border-accent/40"
        onClick={() => sendRequest('Please end the current workflow.', { source: 'workflow-strip', label: 'Leave the workflow' })}
        data-testid="chat-workflow-leave"
        title="Ask the assistant to end this workflow"
      >
        Leave
      </button>
    </div>
  )
}

const GOAL_REASON: Record<string, string> = {
  user: 'you paused it',
  model: 'the assistant paused it',
  rounds_used_up: 'its rounds are used up',
  card_declined: 'a change was not approved',
  aborted: 'the turn was stopped',
  disconnected: 'the connection closed',
  budget: 'a usage limit was reached',
  error: 'a turn failed',
  needs_review: 'a task step needs review',
  generation_changed: 'the conversation was rebound',
  checked_turn: 'checked answers are on',
}

/**
 * The goal strip (chat harness issue 17): the session's goal and its round
 * budget, from the `goal_state` frame and `/chat/history`. Pause stops
 * further rounds after the running one; Resume (only a person resumes a
 * paused or blocked goal) grants fresh rounds and sends a turn; Stop clears
 * the goal and stops the running round.
 */
export function GoalStrip() {
  const goal = useChatStore((s) => s.goal)
  const sessionId = useChatStore((s) => s.sessionId)
  const setGoal = useChatStore((s) => s.setGoal)
  const sendRequest = useChatStore((s) => s.sendRequest)
  const [busy, setBusy] = useState(false)
  if (!goal || goal.phase === 'complete') return null
  const act = async (action: 'pause' | 'resume' | 'stop') => {
    if (!sessionId || busy) return
    setBusy(true)
    try {
      const r = await postChatGoal(sessionId, action)
      if (r.ok) {
        setGoal(r.goal ?? null)
        if (action === 'resume') {
          sendRequest('Continue toward the goal.', { source: 'goal-strip', label: 'Resume the goal' })
        }
      }
    } finally {
      setBusy(false)
    }
  }
  const button = 'px-1.5 py-0.5 rounded border border-border text-muted hover:text-text hover:border-accent/40 disabled:opacity-50'
  const why = goal.reason ? (GOAL_REASON[goal.reason] ?? goal.reason) : null
  return (
    <div
      className="mx-3 mt-2 px-2.5 py-1.5 text-[11px] rounded border border-accent/40 bg-accent/5 flex items-center gap-2"
      data-testid="chat-goal-strip"
      data-phase={goal.phase}
    >
      <span className="text-muted">Goal</span>
      <span className="text-text font-medium truncate" data-testid="chat-goal-objective" title={goal.objective}>
        {goal.objective}
      </span>
      <span className="text-muted">·</span>
      <span className="text-text whitespace-nowrap" data-testid="chat-goal-rounds">
        round {goal.rounds_used} of {goal.max_rounds}
      </span>
      {goal.phase !== 'active' && (
        <span className="text-muted whitespace-nowrap" data-testid="chat-goal-phase">
          {goal.phase}{why ? ` — ${why}` : ''}
        </span>
      )}
      <span className="ml-auto flex gap-1">
        {goal.phase === 'active' ? (
          <button type="button" className={button} disabled={busy} onClick={() => { void act('pause') }}
            data-testid="chat-goal-pause" title="No more rounds start on their own after this one">
            Pause
          </button>
        ) : (
          <button type="button" className={button} disabled={busy} onClick={() => { void act('resume') }}
            data-testid="chat-goal-resume" title="Grant fresh rounds and continue">
            Resume
          </button>
        )}
        <button type="button" className={button} disabled={busy} onClick={() => { void act('stop') }}
          data-testid="chat-goal-stop" title="Clear the goal and stop the running round">
          Stop
        </button>
      </span>
    </div>
  )
}

/**
 * The Choice card (chat harness issue 04): what `ask_user` renders. A pick
 * goes out as the next user message through the request queue — labelled
 * "<title>: <option>" in the transcript — so the assistant's next turn
 * starts with the answer. Nothing blocks on it: the user can equally type
 * an answer, and the card goes away when the next turn starts.
 *
 * Issue 15: `detail` is rendered as Markdown under the question; with
 * `multi_select` a click toggles an option and one Send button sends the
 * picks, in option order, joined by "; "; a `plan_review` card is marked as
 * one and shows `detail` as the plan (presentation only, same answer).
 */
export function ChoiceCard({ companion = false, target = null, inputOpen = false, onFreeText }: {
  companion?: boolean; target?: HTMLElement | null; inputOpen?: boolean; onFreeText?: () => void;
} = {}) {
  const choice = useChatStore((s) => s.choice)
  const setChoice = useChatStore((s) => s.setChoice)
  const sendRequest = useChatStore((s) => s.sendRequest)
  const streaming = useChatStore((s) => s.streaming)
  const [picked, setPicked] = useState<string[]>([])
  // A new card starts with nothing picked.
  useEffect(() => { setPicked([]) }, [choice])
  // A new card takes focus only from the chat itself (or from nowhere): never from a field
  // elsewhere in the app, nor from a chat field with text in it. A status line names it.
  const cardRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!choice) return
    const a = document.activeElement
    const nowhere = !a || a === document.body
    const inChat = a instanceof Element && !!a.closest('[data-testid="chat-panel"], [data-testid="companion-anchor"]')
    const typing = (a instanceof HTMLTextAreaElement || a instanceof HTMLInputElement) && a.value !== ''
    if ((nowhere || inChat) && !typing) cardRef.current?.focus()
  }, [choice])
  // The question is named once through the chat's shared polite status region.
  const announce = useChatAnnouncer(s => s.announce)
  useEffect(() => { if (choice) announce(`Question: ${choice.title}`) }, [choice, announce])
  if (!choice) return null
  const multi = choice.multi_select === true
  const planReview = choice.intent === 'plan_review'
  // Study harness 08: a run's plan review carries its envelope and three verdicts.
  const run = planReview ? runUnderReview(useChatStore.getState().messages) : null
  const send = (answer: string) => {
    sendRequest(answer, { source: 'choice-card', label: `${choice.title}: ${answer}`,
      ...(choice.requiresChecked ? { requiresChecked: true } : {}) })
    setChoice(null)
  }
  const decide = (v: EnvelopeVerdict) => {
    if (!run) return
    if (v.verdict === 'change') { send('Change'); return }
    const label = v.verdict === 'unattended' ? 'Approve and run unattended' : 'Approve, step by step'
    sendRequest(label, { source: 'choice-card', label: `${choice.title}: ${label}`,
      harness: { envelope_decision: { task_id: run.taskId, ...v } } })
    setChoice(null)
  }
  const toggle = (label: string) =>
    setPicked((cur) => (cur.includes(label) ? cur.filter((l) => l !== label) : [...cur, label]))
  const sendPicked = () =>
    send(choice.options.map((o) => o.label).filter((l) => picked.includes(l)).join('; '))
  const card = (
    <div
      ref={cardRef}
      tabIndex={-1}
      className={`border border-accent/50 bg-accent/5 rounded p-3 mx-3 my-2 focus:outline focus:outline-2 focus:outline-offset-2 focus:outline-accent ${inputOpen ? 'max-xl:hidden' : ''}`}
      data-testid="chat-choice-card"
      data-intent={planReview ? 'plan_review' : 'choice'}
      role="group"
      aria-labelledby="chat-choice-title"
    >
      {planReview && (
        <div className="text-[10px] uppercase tracking-wide text-eyebrow mb-1"
          data-testid="chat-choice-intent">Plan review</div>
      )}
      <div id="chat-choice-title" className="text-sm font-medium mb-1 text-text"
        data-testid="chat-choice-title">
        {choice.title}
      </div>
      <div className="text-[12px] text-text/90 mb-2" data-testid="chat-choice-question">
        {choice.question}
      </div>
      {choice.detail && (
        <div
          className={`text-[12px] text-text/90 mb-2 overflow-y-auto rounded border border-border bg-bg-2/40 px-2.5 py-1.5 ${
            planReview ? 'max-h-80' : 'max-h-48'
          }`}
          data-testid="chat-choice-detail"
          tabIndex={0}
          role="region"
          aria-label={`${choice.title}: details`}
        >
          <ChatMarkdown>{choice.detail}</ChatMarkdown>
        </div>
      )}
      {run && <EnvelopeSection taskId={run.taskId} proposed={run.envelope} disabled={streaming} onVerdict={decide} />}
      {!run && <div className="flex flex-col gap-1.5">
        {choice.options.map((o) => (
          <button
            key={o.label}
            type="button"
            disabled={streaming}
            onClick={() => (multi ? toggle(o.label) : send(o.label))}
            aria-pressed={multi ? picked.includes(o.label) : undefined}
            data-testid="chat-choice-option"
            data-recommended={o.recommended ? 'true' : undefined}
            className={`text-left px-2.5 py-1.5 text-[12px] rounded border transition-colors disabled:opacity-50 disabled:pointer-events-none ${
              multi && picked.includes(o.label)
                ? 'border-accent bg-accent/25'
                : o.recommended
                ? 'border-accent/70 bg-accent/10 hover:bg-accent/20'
                : 'border-border bg-bg-2/60 hover:bg-bg-3/50 hover:border-accent/40'
            }`}
          >
            {multi && (
              <span aria-hidden="true" className="mr-1.5 text-accent">
                {picked.includes(o.label) ? '☑' : '☐'}
              </span>
            )}
            <span className="font-medium text-text">{o.label}</span>
            {o.recommended && (
              <span className="ml-2 text-[10px] uppercase tracking-wide text-eyebrow"
                data-testid="chat-choice-recommended">Recommended</span>
            )}
            {o.description && (
              <div className="text-[11px] text-muted mt-0.5">{o.description}</div>
            )}
          </button>
        ))}
      </div>}
      {multi && (
        <button
          type="button"
          disabled={streaming || picked.length === 0}
          onClick={sendPicked}
          data-testid="chat-choice-send"
          className="mt-2 px-2.5 py-1 text-[12px] rounded border border-accent/70 bg-accent/10 hover:bg-accent/20 disabled:opacity-50 disabled:pointer-events-none"
        >
          {picked.length > 1 ? `Send ${picked.length} choices` : 'Send choice'}
        </button>
      )}
      {!run && choice.allow_free_text && (
        <div className="text-[11px] text-muted mt-2" data-testid="chat-choice-free-text">
          {onFreeText ? <button type="button" className="underline" onClick={onFreeText}>
            Type another answer
          </button> : 'Or type your own answer below.'}
        </div>
      )}
    </div>
  )
  return companion && target ? createPortal(card, target) : card
}

/** How a message was sent, beyond its text and files. */
type SendOptions = {
  fromCard?: boolean
  label?: string
  /** Live admission only — omit for typed / hub-card sends. */
  utterance_id?: string
  generation?: number
  requiresChecked?: boolean
  gapFollowup?: SourceGapDraft
  /** LC-12: the harness writes this turn's message; the transcript shows a marker. */
  continuation?: PlanContinuation
  /** A plan card's verdict (COP-1 Continue, an envelope decision): the server writes the message. */
  harness?: HarnessTurn
  /** "Try again" on a refused message: sent as it was, whatever the composer says by now. */
  resend?: { checked: boolean; voice: boolean }
}

/**
 * Failures a fresh attempt could plausibly clear on its own.
 *
 * Mirrors `chat_service._RETRYABLE_SDK_KINDS` (rate_limited / upstream_error)
 * rather than inventing a second list, plus the two the server does NOT retry
 * inside a turn but a NEW turn resolves: an unexplained internal_error, and a
 * tool-call cap that resets per turn.
 *
 * Everything else is excluded on purpose. A missing or rejected key, a name
 * collision, a file over the size cap — none of those change because you
 * asked again, and a button that cannot work is worse than no button: it
 * teaches the user the button is a lie.
 */
const RETRYABLE_ERROR_KINDS = new Set([
  'rate_limited', 'upstream_error', 'internal_error', 'tool_call_cap_exceeded',
  'chat_server_busy',
])
// Exported for ChatPanel.hubDesignPanel.test.tsx only: drives the ui_event
// navigate path without standing up a streamed turn.
export const APPLY_UI_NAVIGATE_FOR_TEST = applyUiNavigate

// Exported for the completeness test only (N-6): a kind listed here without
// KIND_COPY renders a retry button under a raw snake_case title.
export const RETRYABLE_ERROR_KINDS_FOR_TEST = RETRYABLE_ERROR_KINDS

/**
 * Task 14 — single source of truth for the error banner's copy.
 *
 * Used to be three hand-maintained structures that had to agree by hand: a
 * ~28-line `error_kind === 'x' && 'Title'` chain, a NEGATED array of the same
 * ~28 strings gating the raw-kind fall-through, and a third allowlist (below,
 * `TOOL_ERROR_BANNER_KINDS`) deciding which `tool_error` frames get promoted
 * to this banner at all. Adding a kind to the title chain and forgetting the
 * negated list silently printed the title AND the raw kind; the reverse
 * printed nothing. The fall-through below is now DERIVED from this map's
 * keys (`!(kind in KIND_COPY) && kind`), so the two can no longer disagree —
 * see the completeness test in ChatPanel.profile.test.tsx.
 *
 * Every title for a kind that predates this map is copied byte-for-byte from
 * the old per-kind JSX condition it replaces — this migration does not
 * restyle existing copy.
 *
 * SECURITY: no title/body added here may name an identifier (email, user id,
 * org id, project uuid) or a full base_url. The dynamic `error.message` row
 * (rendered unconditionally, unchanged) is the server's own text, already
 * constrained to host:port at most — this map's static copy must not widen
 * that.
 */
export const KIND_COPY: Record<
  string,
  { title: string; body?: string; action?: 'open-settings' | 'new-chat' }
> = {
  project_exists: { title: 'Project name already exists' },
  descendants_exist: { title: 'Project has descendants' },
  confirmation_expired: { title: 'Confirmation expired' },
  // Live copilot 48d (LC48D-APPROVAL-1): the server restarted, so the approval card was lost and nothing ran.
  confirmation_lost_on_restart: { title: 'The server restarted: ask again' },
  // Study harness 37: a grant whose intake digest is not the card's (the inputs changed since it was shown).
  intake_stale: { title: 'The inputs changed: review them again' },
  // Chat harness issue 18: approvals fail closed when they cannot be recorded.
  approval_unavailable: {
    title: 'Approval could not be recorded',
    body: 'The action did not run. The app could not write its approval log, usually because its data folder is full or not writable.',
  },
  user_restriction: {
    title: 'Blocked by your saved rule',
    body: 'Your personal rule for this project allows read tools only. Open Access and approvals to inspect or change it. This action did not run.',
  },
  restriction_unavailable: {
    title: 'Saved restrictions unavailable',
    body: 'The assistant could not verify your saved project rules, so this action did not run. Refresh Access and approvals before requesting it again.',
  },
  rate_limited: { title: 'Rate limited' },
  unauthorized: { title: 'API key rejected' },
  // Fix round 1 (Task 14) — body left unset here on purpose: it's computed
  // in ErrorBanner from the active profile's LABEL (client-side, from
  // useChatProfiles()), not a static string — see `body` in ErrorBanner.
  missing_api_key: { title: 'API key missing' },
  // P-2 — the acting account stopped being active mid-turn.
  inactive_acting_user: { title: 'Account is no longer active' },
  // Its twin, found by the tool-error manifest (2026-09-10). Both are raised
  // by the SAME helper — `_acting()` in chat_tools.py, seven lines apart — so
  // the reachability argument written out below for `inactive_acting_user`
  // covers this one word for word. The Task 14 correction routed one and left
  // the other, which is the asymmetry a subset test structurally cannot see.
  no_acting_user: { title: 'Not signed in' },
  // W-1 — kinds the server can genuinely emit that had no entry, so the
  // banner printed the raw snake_case kind as its title with no action.
  // `unknown_profile_id` matters most: C-4 made it a REACHABLE path (before
  // that fix the server never refused an unconfigured id at all), and it
  // fires for every open chat the moment a super-admin deletes a profile.
  // No action: the deep-link target renders `null` for an ordinary member (a
  // 403 maps to null in `fetchLLMSettingsOrNull`), so the button opened an
  // empty panel — and both server emitters already say "Pick a profile from
  // the model menu", which is the member-visible chat-header dropdown.
  unknown_profile_id: { title: "This chat's model profile can't be used" },
  active_profile_unusable: { title: "The chosen model profile can't be used" },
  not_authorized: { title: 'Not allowed for your account' },
  tool_not_offered: { title: 'The model asked for a tool it was not offered' },
  invalid_request: { title: 'The model endpoint rejected the request' },
  upstream_error: { title: 'The model endpoint returned an error' },
  // Was reachable from three emitters AND already listed in
  // RETRYABLE_ERROR_KINDS above — the file knew the kind in one constant and
  // not the other, so the retry button appeared under a raw snake_case title.
  internal_error: { title: 'Something went wrong on the server' },
  assurance_unavailable: { title: 'Checked answers are unavailable' },
  assurance_context_changed: { title: 'The project changed while checking the answer' },
  assurance_context_persistence_failed: { title: 'Checked conversation state could not be saved' },
  wrong_replica: { title: 'This chat belongs to another application worker' },
  assurance_publication_failed: { title: 'The checked answer could not be published' },
  assurance_access_revoked: { title: 'You no longer have access to this project' },
  assurance_project_deleted: { title: 'This project was deleted' },
  source_gap_followup_unavailable: { title: 'Prepare this follow-up again',
    body: 'Refresh Activity and inspect the source gap before preparing a new checked request.' },
  invalid_source_gap_followup: { title: 'This follow-up requires the exact checked request' },
  task_checkpoint_failed: {
    title: 'Task progress could not be saved',
    body: 'Inspect the task before retrying.',
  },
  turn_already_in_flight: { title: 'A turn is already running' },
  chat_server_busy: { title: 'Your message was not sent' },
  chat_access_ended: { title: 'This turn has stopped' },
  project_switched_mid_turn: { title: 'The active project changed mid-turn' },
  [PROJECT_REPLACED]: { title: RELOAD_NEEDED },
  unknown_session: { title: 'That chat session is no longer known' },
  sdk_not_installed: { title: 'Provider SDK is not installed' },
  solver_in_flight: { title: 'Solver in flight' },
  parallel_destructive_not_allowed: { title: 'Multiple destructive actions in one turn' },
  tool_call_cap_exceeded: { title: 'Tool call limit reached this turn' },
  // Phase D — chatbot upload error_kinds
  file_too_large: { title: 'File exceeds the 25 MB cap' },
  empty_file: { title: 'Uploaded file is empty' },
  invalid_filename: { title: 'Filename contains invalid characters' },
  unsupported_mime: { title: 'File type not supported' },
  mime_type_mismatch: { title: 'File type mismatch — declared vs. actual content' },
  upload_quota_exceeded: { title: 'Per-project upload quota reached' },
  upload_not_found: { title: 'Referenced upload no longer exists' },
  image_too_large: { title: 'Image exceeds the 10 MB multimodal cap' },
  too_many_multimodal_blocks: { title: 'Too many attachments (max 20)' },
  mime_not_allowlisted_for_multimodal: {
    title: 'File type cannot be attached — use the read tool instead',
  },
  load_not_found: { title: 'Load name not in network' },
  snapshot_count_mismatch: { title: 'Row count does not match network snapshots' },
  snapshot_range_mismatch: { title: 'Time range does not match network snapshots' },
  time_column_parse_error: { title: 'Time column could not be parsed as datetimes' },
  value_column_parse_error: { title: 'Value column has non-numeric data' },
  image_analysis_timeout: { title: 'Vision call timed out (30 s)' },
  vision_invalid_json: { title: 'Vision response was not valid JSON' },
  vision_call_failed: { title: 'Vision call failed' },

  // Task 14 — new kinds, fix-oriented copy.
  unreachable: {
    title: 'Could not reach the model endpoint.',
    body: 'If this is a local endpoint, it likely needs to be started. Check the model settings.',
    action: 'open-settings',
  },
  capability_unsupported: {
    // llm_provider seam + chat_service's capability checks already send a
    // message naming the capability and the profile LABEL (never an
    // id/base_url — see chat_service.py's `capability_unsupported` frames).
    // That renders in the unconditional `error.message` row below, so this
    // entry stays generic and adds no body of its own — inventing a second
    // description would just repeat the server's, or drift from it.
    title: "This model doesn't support that.",
    action: 'open-settings',
  },
  profile_switch_requires_new_chat: {
    title: 'This model needs a fresh chat.',
    action: 'new-chat',
  },
}

/**
 * The subset of KIND_COPY kinds that can arrive on a `tool_error` SSE frame
 * and should be promoted to this banner instead of staying a gray tool-line
 * in the message list.
 *
 * Fix round 1 (Task 14) — CORRECTION, recorded rather than quietly edited:
 * this comment previously claimed `inactive_acting_user` surfaces ONLY on
 * the top-level chat-stream `error` frame and can never arrive as a
 * `tool_error`, and excluded it here on that basis. That claim was
 * investigated and written down as verified, and it was backwards.
 * Re-traced properly this round: `inactive_acting_user` is raised in
 * exactly one place, `_acting()` in `chat_tools.py:1464`. `_acting()` has
 * six call sites, ALL inside tool handlers reached through `_route` /
 * `_authorized_project`. `_dispatch_real_tool_call`
 * (`chat_service.py`, ~line 3824) wraps every handler call in
 * `except Exception`, reads `error_kind` off `exc.detail`, and YIELDS a
 * `tool_error` frame — it does not re-raise, so nothing raised inside a
 * tool handler reaches the top-level `error`-frame catch-all.
 * `inactive_acting_user` can therefore ONLY arrive as a `tool_error`, the
 * opposite of the old claim. Excluding it meant an account deactivated
 * mid-turn showed a generic, truncated gray tool line instead of the
 * "Account is no longer active" banner `KIND_COPY` already had copy for.
 * Included below now, with a routing test
 * (`ChatPanel.profile.test.tsx`) asserting a `tool_error` frame of this
 * kind renders the banner and its title.
 *
 * Every string here is still checked against KIND_COPY by a test so a typo
 * or a stale rename fails loudly instead of silently falling through to
 * the raw kind.
 */
/** Shows the app's banner with the Reload when the open project was replaced. */
function showIfReplaced(kind: string) {
  if (kind !== PROJECT_REPLACED) return
  const ui = useUIStore.getState()
  ui.setProjectReplaced(ui.currentProject)
}

/** Banner kinds whose banner only repeats a denied line's reason (issue 04 S4a). */
const DENIED_LINE_ONLY_KINDS: ReadonlySet<string> = new Set(['confirmation_expired', 'approval_unavailable', 'user_restriction'])

export const TOOL_ERROR_BANNER_KINDS = new Set([
  'project_exists', 'descendants_exist',
  'confirmation_expired', 'confirmation_lost_on_restart', 'approval_unavailable', 'rate_limited',
  'user_restriction', 'restriction_unavailable',
  'unauthorized', 'missing_api_key',
  'inactive_acting_user',
  'solver_in_flight', 'parallel_destructive_not_allowed',
  PROJECT_REPLACED,
  'tool_call_cap_exceeded',
  'assurance_unavailable', 'assurance_context_changed', 'assurance_context_persistence_failed', 'assurance_publication_failed',
  'assurance_access_revoked', 'assurance_project_deleted',
  'wrong_replica',
  'task_checkpoint_failed',
  // `set_active_profile` raises these as HTTPExceptions, which the dispatcher
  // converts to `tool_error` frames — so copy alone was unreachable and the
  // user got the truncated gray tool line. Same shape as the
  // `inactive_acting_user` correction above; this is its sibling.
  'not_authorized', 'unknown_profile_id', 'active_profile_unusable',
  // Emitted by the capability guard when an endpoint asks for a tool that was
  // never offered for this turn.
  'tool_not_offered',
  // Found by `pypsa-gui/tool-error-kinds.json` and its two guards
  // (2026-09-10), which are the first thing able to see this direction at all.
  //
  // `no_acting_user` is `inactive_acting_user`'s twin: the SAME `_acting()`
  // helper raises both, seven lines apart in chat_tools.py, so every word of
  // the reachability argument above applies unchanged. The Task 14 correction
  // routed one and left the other.
  //
  // `capability_unsupported` already HAD copy right here in KIND_COPY and
  // simply never routed, so a turn refused for lacking vision or tools showed
  // a truncated gray tool line instead of the "This model doesn't support
  // that." banner with its open-settings action — the same unreachable-copy
  // shape, for the third time.
  'no_acting_user', 'capability_unsupported',
  // Phase D — upload-tool errors. Same routing as the chat-stream 'error'
  // frame, so a single user mental model handles every failure surface.
  'file_too_large', 'empty_file', 'invalid_filename',
  'unsupported_mime', 'mime_type_mismatch', 'upload_quota_exceeded',
  'upload_not_found', 'image_too_large', 'too_many_multimodal_blocks',
  'mime_not_allowlisted_for_multimodal', 'load_not_found',
  'snapshot_count_mismatch', 'snapshot_range_mismatch',
  'time_column_parse_error', 'value_column_parse_error',
  'image_analysis_timeout', 'vision_invalid_json', 'vision_call_failed',
])

function ErrorBanner({
  onRetry,
  activeProfileLabel,
  sessionProfile,
}: {
  onRetry: () => void
  // Fix round 1 (Task 14) — the brief's `missing_api_key` broadening: body
  // names the ACTIVE profile so a user on a non-Anthropic profile isn't told
  // to paste an Anthropic key. LABEL only, sourced from the same
  // `selectedProfileMeta` the parent already derives from `useChatProfiles()`
  // — never an id or base_url, and no second query added here.
  activeProfileLabel: string | null
  // C-12 — the same profile the body names, passed on to `ApiKeySetup` so the
  // banner's TEXT and its FORM answer one question rather than two. It used to
  // branch on the instance-wide active profile from `/chat/health`, which a
  // member's session may legitimately differ from — so the body could name a
  // local endpoint while the form below it offered to set ANTHROPIC_API_KEY.
  sessionProfile: { id: string; label: string } | null
}) {
  const error = useChatStore((s) => s.error)
  const setError = useChatStore((s) => s.setError)
  const streaming = useChatStore((s) => s.streaming)
  const hasQuestion = useChatStore((s) => s.messages.some((m) => m.role === 'user'))
  const startNewChat = useChatStore((s) => s.startNewChat)
  const isSuperAdmin = useIsSuperAdmin()
  if (!error) return null

  // v6-F2 — cold-path activate is NOT an error from the user's POV; the
  // backend renders it as success on the agent side (no error frame). If
  // somehow a "cold_path" string reaches the error channel, dismiss silently.
  if (error.error_kind === 'cold_path') {
    setError(null)
    return null
  }

  // v4-MAJOR-1 / v6-F1 project_exists — rendered as a typed banner with a
  // hint that the user should retry with force or a new name. v4-MINOR-1
  // descendants_exist — same shape but with the descendant list.
  const copy = KIND_COPY[error.error_kind] as
    | { title: string; body?: string; action?: 'open-settings' | 'new-chat' }
    | undefined

  // `missing_api_key`'s body can't live as a static KIND_COPY string — it
  // names WHICH profile is missing a key, known only client-side from the
  // profiles query, not from the server's error message. Falls back to no
  // body (old behaviour) when the active profile isn't resolved yet, rather
  // than fabricating a label.
  const body =
    copy?.body ??
    (error.error_kind === 'missing_api_key' && activeProfileLabel
      ? `Currently using the "${activeProfileLabel}" profile.`
      : error.error_kind === 'active_profile_unusable' && isSuperAdmin
      ? 'To change it for all chats, open Settings.'
      : undefined)

  return (
    <div
      // A turn that failed is an interruption, not a status update — the
      // user is waiting on a reply that is not coming. `alert` announces it
      // without moving focus, which is right here: there is nothing in the
      // banner to operate except the API-key form, and that case renders its
      // own labelled controls.
      role="alert"
      className="border-l-2 border-rose-500 bg-rose-500/5 px-3 py-2 mx-3 my-2 text-xs"
      data-testid="chat-error-banner"
      data-error-kind={error.error_kind}
    >
      <div className="font-medium text-rose-400 mb-1">
        {error.title ?? copy?.title ?? error.error_kind}
      </div>
      <div className="text-muted whitespace-pre-wrap">{error.message}</div>
      {body && (
        <div className="text-muted text-[11px] whitespace-pre-wrap mt-1">{body}</div>
      )}
      {/*
        U-1 — "API key missing" used to be a dead end. In the packaged app it
        was THE state: the bundle ships no `backend/.env` on purpose, so this
        banner was every user's entire experience of the assistant, with
        nothing anywhere to act on. The setup form renders inline here rather
        than on a settings page, because this is where the user is when they
        find out.
      */}
      {error.error_kind === 'missing_api_key' && <ApiKeySetup sessionProfile={sessionProfile} />}
      <div className="flex items-center gap-3 mt-2">
        {/* The failure modes above are the ONLY place a user could previously
            end up with their question on screen, an error on screen, and
            nothing to click. `rate_limited` is transient and self-healing —
            the textbook one-click retry — and it was a dead end. */}
        {RETRYABLE_ERROR_KINDS.has(error.error_kind) && hasQuestion && !streaming && (
          <button
            className="text-[10px] underline text-rose-300 hover:text-rose-200"
            onClick={() => { setError(null); onRetry() }}
            data-testid="chat-error-retry"
          >
            Try again
          </button>
        )}
        {copy?.action === 'open-settings' && (
          <button
            className="text-[10px] underline text-rose-300 hover:text-rose-200"
            onClick={() => {
              // Deep-link straight to the model/profile settings section
              // (Task 15's `requestSettingsSection`/AssistantModelSettings),
              // not just the settings panel in general.
              useUIStore.getState().requestSettingsSection('assistant-model')
              useUIStore.getState().setSlidePanel('settings')
            }}
            data-testid="chat-error-open-settings"
          >
            Open settings
          </button>
        )}
        {copy?.action === 'new-chat' && (
          <button
            className="text-[10px] underline text-rose-300 hover:text-rose-200"
            onClick={() => startNewChat()}
            data-testid="chat-error-start-new-chat"
          >
            Start new chat
          </button>
        )}
        <button
          className="text-[10px] underline text-muted hover:text-text"
          onClick={() => setError(null)}
        >
          Dismiss
        </button>
      </div>
    </div>
  )
}

// ──────────────────────────────────────────────────────────────────────
// Phase D — Upload chip strip + replayed-message attachment chips
// ──────────────────────────────────────────────────────────────────────

function _mimeIcon(mime: string): string {
  if (mime.startsWith('image/')) return '🖼️'
  if (mime === 'application/pdf') return '📄'
  if (mime.includes('spreadsheet') || mime === 'text/csv') return '📊'
  if (mime.includes('wordprocessingml')) return '📝'
  if (mime === 'text/markdown' || mime === 'text/plain') return '📝'
  return '📎'
}

function _formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

interface UploadChipStripProps {
  uploads: UploadMetaUI[]
  attachedFileIds: string[]
  toggleAttached: (fileId: string) => void
  onDelete: (fileId: string, filename: string) => void
  currentProject: string | null
}

function UploadChipStrip({
  uploads, attachedFileIds, toggleAttached, onDelete, currentProject,
}: UploadChipStripProps) {
  if (!currentProject || uploads.length === 0) return null
  const attachedSet = new Set(attachedFileIds)
  return (
    <div
      className="border-t border-border bg-bg-2/60 px-2 py-1.5 shrink-0 max-h-32 overflow-y-auto"
      data-testid="chat-upload-chip-strip"
      aria-live="polite"
    >
      <div className="text-[10px] uppercase tracking-wider text-muted mb-1">
        Files in this project ({uploads.length})
      </div>
      <div className="flex flex-wrap gap-1.5">
        {uploads.map((u) => {
          const attached = attachedSet.has(u.file_id)
          const isExport = u.kind === 'agent_export'
          return (
            <div
              key={u.file_id}
              className={
                'flex items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] ' +
                (isExport
                  ? 'bg-accent/15 border-accent/40 '
                  : 'bg-bg border-border ') +
                (attached ? '' : 'opacity-50')
              }
              data-testid="chat-upload-chip"
              data-kind={u.kind}
              data-attached={attached ? 'true' : 'false'}
              title={
                attached
                  ? `${u.filename} (${_formatSize(u.size)}) — attached to next message`
                  : `${u.filename} (${_formatSize(u.size)}) — NOT attached`
              }
            >
              <input
                type="checkbox"
                className="h-3 w-3 accent-accent cursor-pointer"
                checked={attached}
                onChange={() => toggleAttached(u.file_id)}
                aria-label={`Attach ${u.filename} to next message`}
              />
              <span>{_mimeIcon(u.mime)}</span>
              <span className="truncate max-w-[200px]" title={u.filename}>
                {u.filename}
              </span>
              <span className="text-muted text-[10px]">
                {_formatSize(u.size)}
              </span>
              {/* Phase D polish #4 — PDF page-count + truncation badge. */}
              {u.mime === 'application/pdf' && u.page_count != null && (
                u.truncated_to_100_pages ? (
                  <span
                    className="text-[10px] px-1 py-0.5 rounded bg-warn/20 border border-amber-500/40 text-amber-400"
                    title={`Only the first 100 of ${u.page_count} pages will be attached to the next message. The full file remains on disk and can be downloaded.`}
                    data-testid="chat-chip-pdf-truncated"
                  >
                    ⚠ 100 / {u.page_count} pgs
                  </span>
                ) : (
                  <span
                    className="text-[10px] text-muted"
                    title={`${u.page_count} pages — well under the 100-page cap.`}
                  >
                    {u.page_count} pgs
                  </span>
                )
              )}
              {isExport && (
                <a
                  href={approvedChatHref(getUploadBlobUrl(currentProject, u.file_id), ['upload']) ?? undefined}
                  download={u.filename}
                  className="text-link underline underline-offset-2 px-0.5"
                  title={`Download ${u.filename}`}
                  aria-label={`Download ${u.filename}`}
                  data-testid="chat-chip-download"
                >
                  ↓
                </a>
              )}
              <button
                className="text-muted hover:text-rose-400 px-0.5"
                onClick={() => onDelete(u.file_id, u.filename)}
                title={`Delete ${u.filename}`}
                aria-label={`Delete ${u.filename}`}
                data-testid="chat-chip-delete"
              >
                ×
              </button>
            </div>
          )
        })}
      </div>
    </div>
  )
}

/**
 * Collapsible live log for long-running tools (solver PHASE/VALIDATION
 * lines, import progress). Progress is retained after the tool completes
 * so users can re-open the panel under a ✓ row; the Zustand slice caps
 * lines per tool_use_id (see appendToolProgress).
 */
/** Per tool call, what the Progress block's user did, so the block keeps it when it
 * moves from the request row to the result row (issue 19, UX 36). */
type ToolProgressUi = { open: Set<string>; focused: string | null }

function ToolProgressDetails({ toolUseId, ui }: { toolUseId: string; ui: ToolProgressUi }) {
  const lines = useChatStore((s) => s.toolProgress[toolUseId] ?? EMPTY_TOOL_PROGRESS)
  const [open, setOpen] = useState(() => ui.open.has(toolUseId))
  const summaryRef = useRef<HTMLElement>(null)
  const shown = lines.length > 0
  useLayoutEffect(() => {
    const summary = summaryRef.current
    if (!summary) return undefined
    // The toggle had focus in the row it left: give it back here, not to <body>.
    if (ui.focused === toolUseId) { ui.focused = null; summary.focus() }
    // Runs before React removes the node, so focus can still be read.
    return () => { if (document.activeElement === summary) ui.focused = toolUseId }
  }, [ui, toolUseId, shown])
  if (lines.length === 0) return null
  return (
    <details
      className="mt-1 rounded border border-border/60 bg-bg-2/30"
      data-testid="chat-tool-progress"
      data-tool-use-id={toolUseId}
      open={open}
      onToggle={(e) => {
        const now = e.currentTarget.open
        if (now) ui.open.add(toolUseId); else ui.open.delete(toolUseId)
        setOpen(now)
      }}
    >
      <summary ref={summaryRef} className="cursor-pointer select-none px-2 py-1 text-[10px] text-muted hover:text-text">
        Progress ({lines.length} line{lines.length === 1 ? '' : 's'})
      </summary>
      <pre
        className="max-h-48 overflow-y-auto px-2 pb-2 text-[10px] leading-snug text-muted whitespace-pre-wrap break-all"
        data-testid="chat-tool-progress-lines"
      >
        {lines.map((row, i) => (
          <div key={`${i}-${row.kind}`}>
            {row.kind ? `[${row.kind}] ` : ''}{row.line}
          </div>
        ))}
      </pre>
    </details>
  )
}

const EMPTY_TOOL_PROGRESS: { kind: string; line: string }[] = []

/** Live-voice 11c — the state of the panel's detached progress observer. */
export interface MonitorLineState {
  toolUseId: string
  /** monitoring: the stream is open · stopped: Stop monitoring was pressed ·
   *  lost: the stream gave up · ended: the server closed it (the monitor is gone). */
  state: 'monitoring' | 'stopped' | 'lost' | 'ended'
  /** One muted line after a gap; replaced, never repeated. */
  note?: string
}

export const MONITOR_WORDS = {
  stop: 'Stop monitoring',
  keepsRunning: 'the job keeps running',
  stopped: 'Not monitoring. The job is still running.',
  lost: 'Lost the progress stream. The job keeps running.',
  caughtUp: 'Reconnected. Showing where the job stands now.',
} as const

/**
 * The line under the watched tool row: Stop monitoring while the stream is
 * open, then what happened to it. Cancelling the job is the separate cancel
 * card; this line never cancels anything.
 */
function DetachedMonitorLine({ line, onStop }: { line: MonitorLineState; onStop: () => void }) {
  const note = line.note
    ? <div className="text-[10px] text-muted" data-testid="chat-monitor-note">{line.note}</div>
    : null
  if (line.state === 'ended') return note
  return (
    <div className="mt-1" data-testid="chat-monitor-line" data-state={line.state}>
      {note}
      {line.state === 'monitoring' ? (
        <div className="flex items-center gap-2 text-[10px] text-muted">
          <button
            type="button"
            onClick={onStop}
            className="rounded border border-border px-1.5 py-0.5 text-[10px] text-text hover:bg-bg-2 focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent"
            data-testid="chat-stop-monitoring"
          >
            {MONITOR_WORDS.stop}
          </button>
          <span>{MONITOR_WORDS.keepsRunning}</span>
        </div>
      ) : (
        <div className="text-[10px] text-muted" role="status">
          {line.state === 'stopped' ? MONITOR_WORDS.stopped : MONITOR_WORDS.lost}
        </div>
      )}
    </div>
  )
}

/** The fields of a 11a job view that the results refresh reads. */
export interface TerminalJobView {
  outcome?: string | null
  input_revision?: number | null
}

/**
 * Live-voice 11c (C3/R1): after a watched job ends, refresh the open project's
 * network and results in place, only when all of these hold:
 * - the job succeeded;
 * - it recorded the edit counter it started from (`input_revision`, 11a);
 * - the tab still shows the project the turn ran in (by name, so a rename
 *   during the job fails closed);
 * - that project's edit counter is still the one the job started from (a
 *   Solve does not move it, so a match means nothing was edited since).
 * Never navigates and shows no toast. The server sends `job` only for the
 * session's own project and only to its owner (null otherwise).
 */
export async function refreshIfStillCurrent(
  qc: QueryClient, job: TerminalJobView | null, originProject: string | null,
): Promise<boolean> {
  if (!job || job.outcome !== 'succeeded') return false
  if (typeof job.input_revision !== 'number') return false
  const project = useUIStore.getState().currentProject
  if (!project || project !== originProject) return false
  let revision: number | undefined
  try {
    revision = (await networkApi.undoInfo()).network_revision
  } catch {
    return false
  }
  if (useUIStore.getState().currentProject !== project) return false
  if (revision !== job.input_revision) return false
  invalidateNetworkQueries(qc, project)
  return true
}

// `ChatEmptyState` used to live here — the no-project primer, with the two
// CustomEvent buttons Sidebar listens for. It is now the no-project BRANCH of
// ChatLaunchGreeting, which carries both its copy and its testids, so the
// event bridge (`chat:open-project-picker` / `chat:open-new-project-wizard`)
// is unchanged and Sidebar needed no edit.

/** The user's message that the reply at `index` answers (the last one before
 *  it): a model name it names stays raw in the reply (expert-catalogue §7.3). */
function userTextBefore(messages: ChatMessage[], index = messages.length): string {
  for (let i = index - 1; i >= 0; i--) if (messages[i].role === 'user') return messages[i].content
  return ''
}

/**
 * The three things people need from a message and could not do: take the
 * answer with them, ask again, or fix the question.
 *
 * Hidden while a turn is streaming — but only retry and edit. Both rewind the
 * SERVER history, and `rewind_session` refuses under `_turn_in_flight`, so
 * offering them mid-turn would clear the screen and silently leave the model's
 * context untouched: the worst outcome, because it looks like it worked. Copy
 * touches nothing and stays.
 *
 * Tool rows get nothing. Their content is a synthetic one-line summary of a
 * call, not something anyone wants on a clipboard or re-asked on its own.
 */
function MessageActions({ message, streaming, onCopy, onRetry, onEdit }: {
  message: ChatMessage
  streaming: boolean
  onCopy: (m: ChatMessage) => void
  onRetry: (m: ChatMessage) => void
  onEdit: (m: ChatMessage) => void
}) {
  if (message.role === 'tool') return null
  const btn = 'px-1 py-0.5 text-[10px] rounded text-muted hover:text-accent hover:bg-panel transition-colors'
  return (
    <div className="flex items-center gap-1 mt-1 opacity-60 hover:opacity-100 transition-opacity">
      <button
        className={btn}
        onClick={() => onCopy(message)}
        title="Copy this message"
        aria-label="Copy this message"
        data-testid={`chat-copy-${message.id}`}
      >
        Copy
      </button>
      {!streaming && message.role === 'assistant' && (
        <button
          className={btn}
          onClick={() => onRetry(message)}
          title="Discard this answer and ask again"
          aria-label="Retry this answer"
          data-testid={`chat-retry-${message.id}`}
        >
          Retry
        </button>
      )}
      {!streaming && message.role === 'user' && (
        <button
          className={btn}
          onClick={() => onEdit(message)}
          title="Put this question back in the composer to change it"
          aria-label="Edit this question"
          data-testid={`chat-edit-${message.id}`}
        >
          Edit
        </button>
      )}
    </div>
  )
}

// The start menu (chat harness issue 03). The chips used to be three arrays
// here; they are now the harness's workflow registry, served by
// `GET /chat/workflows?context=…` so every LLM provider — and any future
// external client — sees the same menu. What remains in the panel is the
// mapping from where the user is to the registry's context, and the render.

/** Which start menu applies: no project → `unbound`; otherwise the UI mode. */
export function workflowContextFor(
  currentProject: string | null,
  uiMode: UiMode,
): WorkflowContext {
  if (!currentProject) return 'unbound'
  return uiMode === 'guided' ? 'guided' : 'expert'
}

export const WORKFLOW_MENU_QUERY_KEY = ['chat', 'workflows'] as const

/** The start menu for one context. `retry: false` and a quiet fetch: the
 *  menu is a courtesy, and a backend that cannot serve it must not toast or
 *  spin — the chips are simply absent, like every other greeting fact. */
export function useWorkflowMenu(context: WorkflowContext, project: string | null = null) {
  return useQuery<WorkflowMenu>({
    queryKey: [...WORKFLOW_MENU_QUERY_KEY, context, project],
    queryFn: () => getWorkflowMenu(context, project),
    retry: false,
    staleTime: 5 * 60_000,
  })
}

// P25 gate B2 — a request a hub-design card sent shows its plain label; the
// text actually sent (tool name, JSON arguments, the instruction to the
// model) stays available, collapsed. Render-only: the history keeps the sent
// text, so a reloaded Improve request is recognised by its §5.7 sentence.
const IMPROVE_REQUEST = /^Apply this recommendation from the study review: "(.+?)"\. Run the tool \w+ with exactly these arguments: /s

export function userMessageLabel(m: Pick<ChatMessage, 'content' | 'display'>): string | null {
  if (m.display) return m.display
  const hit = IMPROVE_REQUEST.exec(m.content)
  // P26: the same plain words the live label uses (delegate.actionLabel).
  return hit ? `Apply this recommendation: ${plainWords(hit[1])}` : null
}

const WRAP = 'whitespace-pre-wrap break-words [overflow-wrap:anywhere]'

function UserMessageText({ message }: { message: ChatMessage }) {
  const label = userMessageLabel(message)
  if (!label) return <span className={WRAP} data-testid="chat-message-text">{message.content}</span>
  return (
    <>
      <span className={WRAP} data-testid="chat-message-label">{label}</span>
      <details className="mt-1 text-[11px] text-muted" data-testid="chat-message-details">
        <summary className="cursor-pointer select-none">Details</summary>
        <span className={`${WRAP} block pt-1 font-mono`} data-testid="chat-message-text">
          {message.content}
        </span>
      </details>
    </>
  )
}

export function ChatStarterChips({
  prompts,
  onPick,
  disabled,
}: {
  /** `label` is the chip, `text` what a click sends, `title` the tooltip. */
  prompts: { label: string; text: string; title?: string }[]
  onPick: (prompt: { label: string; text: string }) => void
  disabled?: boolean
}) {
  return (
    <div
      className="m-3 mt-4"
      data-testid="chat-starter-chips"
    >
      <div className="text-[11px] text-muted mb-2">What would you like to do?</div>
      <div className="flex flex-wrap gap-1.5">
        {prompts.map((p) => (
          <button
            key={p.label}
            type="button"
            disabled={disabled}
            className="px-2.5 py-1 text-[11px] rounded border border-border bg-bg-2/60 text-text hover:bg-bg-3/50 hover:border-accent/40 disabled:opacity-50 disabled:pointer-events-none transition-colors"
            onClick={() => onPick(p)}
            data-testid="chat-starter-chip"
            title={p.title ?? p.text}
          >
            {p.label}
          </button>
        ))}
      </div>
    </div>
  )
}

function ReplayAttachmentChips({ fileIds }: { fileIds: string[] }) {
  // Look up filename + kind from the live uploads slice. Missing files
  // (deleted since the turn) render as muted "Attachment no longer
  // available" chips so the conversation reads consistently.
  const uploads = useChatStore((s) => s.uploads)
  if (!fileIds || fileIds.length === 0) return null
  return (
    <div
      className="flex flex-wrap gap-1 mt-1 text-[10px]"
      data-testid="chat-replay-attachments"
    >
      {fileIds.map((fid) => {
        const u = uploads.find((x) => x.file_id === fid)
        if (!u) {
          return (
            <span
              key={fid}
              className="px-1.5 py-0.5 rounded border border-border bg-bg-2 text-muted italic"
            >
              📎 attachment unavailable
            </span>
          )
        }
        return (
          <span
            key={fid}
            className="px-1.5 py-0.5 rounded border border-border bg-bg-2 text-muted"
            title={u.filename}
          >
            {_mimeIcon(u.mime)} {u.filename}
          </span>
        )
      })}
    </div>
  )
}


export default function ChatPanel({ companionAccessTarget = null, companionChoiceTarget = null }: {
  companionAccessTarget?: HTMLElement | null; companionChoiceTarget?: HTMLElement | null;
}) {
  // Guided swaps the greeting chips for Guided-visible destinations.
  const uiMode = useUIStore(s => s.uiMode)
  const qc = useQueryClient()
  // tool_use_id → safety_tier, written at tool_request, consumed at
  // tool_result / tool_error. `tool_result` frames don't carry the tier, so
  // this map is how a completion knows whether it mutated (assetWrite fix).
  const toolTierRef = useRef(new Map<string, string>())
  const streamNavigationEpoch = useRef(navigationEpoch())
  const streamGenerationRef = useRef(0)
  const streamProjectRef = useRef(useUIStore.getState().currentProject)
  // Issue 11 — detached solver progress observer (GET …/progress). Independent
  // of the turn SSE so reads can continue while the solve still emits lines.
  const progressCleanupRef = useRef<(() => void) | null>(null)
  // Live-voice 11c: the line under the watched tool row (Stop monitoring, and
  // what the stream did), for the one observer this panel holds.
  const [monitorLine, setMonitorLine] = useState<MonitorLineState | null>(null)
  const stopProgressObserver = useCallback(() => {
    try { progressCleanupRef.current?.() } catch { /* idempotent */ }
    progressCleanupRef.current = null
    setMonitorLine(null)
  }, [])
  // Stop monitoring (11b R3): close this stream and tell the server this
  // session stops watching. The job keeps running; nothing is cancelled. A
  // failed POST changes nothing on screen: this panel is no longer watching.
  const stopMonitoring = useCallback(() => {
    const sid = useChatStore.getState().sessionId
    try { progressCleanupRef.current?.() } catch { /* idempotent */ }
    progressCleanupRef.current = null
    setMonitorLine((line) => (line ? { toolUseId: line.toolUseId, state: 'stopped' } : line))
    if (sid) postChatProgressStop(sid).catch(() => { /* the stream is closed either way */ })
  }, [])
  // SC-07 S5b R6: each Site 3D navigate's ACK state, by tool_use_id.
  const [site3dOpen, setSite3dOpen] = useState<Record<string, Site3dOpenState>>({})
  const assuranceRef = useRef<{
    strict: boolean; text: string; approved: ApprovedAnswerFrame | null;
    requested?: boolean;
    turnId?: string; sessionId?: string; project: string | null; completed: boolean;
    navigationCompleted?: Set<string>;
  }>({ strict: false, text: '', approved: null, project: null, completed: false })
  const sessionId = useChatStore((s) => s.sessionId)
  const setSessionId = useChatStore((s) => s.setSessionId)
  const profileId = useChatStore((s) => s.profileId)
  const setProfileId = useChatStore((s) => s.setProfileId)
  const startNewChat = useChatStore((s) => s.startNewChat)
  // Fix round 1 — the hydration effect's dependency; see that effect's
  // comment for why this exists instead of keying on `sessionId`.
  const newChatSeq = useChatStore((s) => s.newChatSeq)
  const messages = useChatStore((s) => s.messages)
  const appendMessage = useChatStore((s) => s.appendMessage)
  const appendTokenDelta = useChatStore((s) => s.appendTokenDelta)
  const appendThinkingDelta = useChatStore((s) => s.appendThinkingDelta)
  const setMessages = useChatStore((s) => s.setMessages)
  const setPending = useChatStore((s) => s.setPending)
  const appendToolProgress = useChatStore((s) => s.appendToolProgress)
  const accrueUsage = useChatStore((s) => s.accrueUsage)
  const streaming = useChatStore((s) => s.streaming)
  const setStreaming = useChatStore((s) => s.setStreaming)
  const setError = useChatStore((s) => s.setError)
  const setStreamCleanup = useChatStore((s) => s.setStreamCleanup)
  const closeStream = useChatStore((s) => s.closeStream)
  const chatError = useChatStore((s) => s.error)

  // Send gate (click-through obstacle 9): without a key every send came back
  // as "API key missing". Only an explicit `false` gates; unknown (probe
  // failed, older backend without the field) stays open — a probe outage
  // must not lock the assistant.
  //
  // P28 A3 (deferred spec §3.1): the gate reads the readiness of the profile
  // the turn RUNS on — the pick (sent as `profile_id`), else the session's
  // bound profile (`/history.bound_profile_id`; `/stream` keeps a bound
  // session's binding when the request names none), else the active one —
  // from the per-profile `chat_ready` on GET /chat/profiles, with `/health`
  // as the active profile's fallback (QA gate B1 of P22.9-FE: a user with no
  // Anthropic key on a working local profile is never locked out; after a
  // reload that profile is the bound one).
  const { ready: effectiveReady } = useChatReadiness()
  const notReady = effectiveReady === false
  // A2 (deferred spec §2.1): while this tab and the backend disagree about the
  // open project, the assistant's tools would write into the BACKEND's project
  // (the stream is a raw fetch — the axios mismatch block never sees it). Send
  // is gated with the banner's sentence until Reload or Switch.
  const projectMismatch = useUIStore((s) => s.projectMismatch)
  const mismatchLine = projectMismatch ? mismatchSentence(projectMismatch) : null

  const currentProject = useUIStore((s) => s.currentProject)
  const sourceGapDraft = useChatStore(s => s.sourceGapDraft)
  useEffect(() => {
    const draft = useChatStore.getState().sourceGapDraft
    if (draft && (draft.projectName !== currentProject || draft.chatSequence !== newChatSeq)) {
      useChatStore.getState().setSourceGapDraft(null)
    }
  }, [currentProject, newChatSeq, sourceGapDraft])
  const checkedCapabilities = useQuery({ queryKey: CHECKED_ANSWERS_QUERY_KEY,
    queryFn: getCheckedAnswerCapabilities, retry: false, refetchInterval: 30_000 })
  const [checkedSelection, setCheckedSelection] = useState<{ project: string | null; chat: number; on: boolean }>(
    { project: null, chat: -1, on: false },
  )
  const optedIntoChecks = checkedSelection.on && checkedSelection.project === currentProject
    && checkedSelection.chat === newChatSeq
  useEffect(() => {
    setCheckedSelection({ project: currentProject, chat: newChatSeq, on: false })
  }, [currentProject, newChatSeq])
  const requiredChecks = checkedCapabilities.data?.mode === 'strict'
  const checksAvailable = !checkedCapabilities.isError && (requiredChecks
    || (checkedCapabilities.data?.mode === 'pilot'
      && Object.values(checkedCapabilities.data.profiles).some(p => p.enabled)))
  // The start menu for where the user is (chat harness issue 03). Fetched
  // whenever the panel is mounted so the chips are known by the time the
  // greeting renders; a click goes through `sendRequest` like a card does.
  const sendRequest = useChatStore((s) => s.sendRequest)
  const setChoice = useChatStore((s) => s.setChoice)
  const setWorkflow = useChatStore((s) => s.setWorkflow)
  const workflowMenu = useWorkflowMenu(workflowContextFor(currentProject, uiMode), currentProject)
  // Read only for the autoscroll effect below — see the dependency-array
  // comment there for why AssistantDock's collapsed state has to be visible
  // here at all.
  const assistantDockOpen = useUIStore((s) => s.assistantDockOpen)
  const assistantEntry = useUIStore((s) => s.assistantEntry)
  const [dictationPanelRequested, setDictationPanelRequested] = useState(false)
  const consumeDictationRequest = useCallback(() => {
    setDictationPanelRequested(false)
  }, [])
  const assistantSpeakEnabled = useUIStore((s) => s.assistantSpeakEnabled)
  const toggleAssistantSpeak = useUIStore((s) => s.toggleAssistantSpeak)
  const resetChatForProjectSwitch = useChatStore((s) => s.resetForProjectSwitch)
  const prevProjectRef = useRef<string | null | undefined>(undefined)

  // #20 — what the last reload recovered. Component state rather than the
  // chat store: both are facts about one hydration, not about the
  // conversation, and neither should survive a project switch or be
  // rehydrated into a transcript.
  const [historyGap, setHistoryGap] = useState<number>(0)
  const [interruptedTurn, setInterruptedTurn] = useState<InterruptedTurn | null>(null)
  // LC-47: the open change set's row labels and each failed row's reason, for its receipt.
  const changeSetRef = useRef<{ labels: Record<string, string>; reasons: Record<string, string>; token: string }>({ labels: {}, reasons: {}, token: '' })

  // Reset chat state on project switch (mirrors simulationStore pattern).
  useEffect(() => {
    if (prevProjectRef.current !== undefined && prevProjectRef.current !== currentProject) {
      if (streamProjectRef.current !== currentProject) streamGenerationRef.current += 1
      stopProgressObserver()
      resetChatForProjectSwitch()
      // N-1 — the recovery banners describe ONE hydration of ONE project, as
      // their declaration comment says. They were only ever reassigned inside
      // a SUCCESSFUL history fetch, so a switch whose fetch fails or is
      // skipped left the previous project's values on screen: project A's
      // quoted user text rendered under project B, and B was falsely accused
      // of a damaged chat.jsonl. Clearing belongs on the switch itself, not
      // on the success path that may never run.
      setHistoryGap(0)
      setInterruptedTurn(null)
    }
    prevProjectRef.current = currentProject
    streamProjectRef.current = currentProject
  }, [currentProject, resetChatForProjectSwitch, stopProgressObserver])

  // N-1 — same for "start a new chat": the banners are about the transcript
  // being replaced, so they must not outlive it. `newChatSeq` is the counter
  // `startNewChat()` bumps unconditionally, for the reason recorded on the
  // hydration effect below.
  const prevNewChatSeqRef = useRef<number>(newChatSeq)
  useEffect(() => {
    if (prevNewChatSeqRef.current !== newChatSeq) {
      streamGenerationRef.current += 1
      stopProgressObserver()
      prevNewChatSeqRef.current = newChatSeq
      setHistoryGap(0)
      setInterruptedTurn(null)
    }
  }, [newChatSeq, stopProgressObserver])

  // Hydrate from chat.jsonl whenever a project becomes active. The backend
  // also rehydrates `session.messages` so subsequent turns can thread prior
  // context into the Anthropic SDK AND benefit from prompt caching (the
  // cache is per-session, so reusing the session_id keeps the cache warm).
  //
  // BEHAVIOUR CHANGE, recorded deliberately: now that AssistantDock mounts
  // ChatPanel for the app's lifetime, this fires at boot for EVERY user with a
  // project open — including one who never opens the assistant — where it
  // previously waited until the 'chat' slide panel was opened. Same for the
  // uploads hydration further down. Both are one GET each, both swallow their
  // errors, and the transcript they replay lands in chatStore rather than on
  // screen, so the cost is a request and some memory, not a failure mode.
  // Deliberately NOT made lazy here: gating hydration on first-open is a
  // design change (it needs a "has the user ever opened the dock" concept and
  // changes when the session_id becomes available for prompt caching), and
  // this branch is a bug fix. Revisit if boot latency is ever measured to care.
  useEffect(() => {
    // C-5 — the consume runs BEFORE the `!currentProject` guard, not after.
    //
    // `startNewChat()` is reachable with no project open: the 🆕 button is
    // disabled only on `streaming`, and AssistantDock mounts this panel for
    // the app's lifetime, so it is clickable on the projects home page (as is
    // the cross-wire `confirmProfileSwitch` path). With the guard first, the
    // flag stayed armed, and the NEXT project to open consumed it and skipped
    // its own hydration — losing that project's transcript AND its
    // `last_session_id`, so server-side thread continuity and prompt-cache
    // warmth went with it.
    //
    // Same defect `newChatSeq` was introduced to fix, reached through a
    // different early return. A one-shot flag has to be consumed on every
    // path that can observe it, or it is not one-shot.
    const suppressed = useChatStore.getState().consumeSuppressHydrationOnce()
    if (!currentProject) return
    // Task 13 — `startNewChat()` (the cross-wire profile-switch confirm, and
    // the header's "New chat" button) clears `messages` and arms
    // `suppressHydrationOnce`, consumed here unconditionally before the
    // messages-length guard: without this, the freshly-cleared store (0
    // messages, exactly the condition the guard below lets through) would
    // re-hydrate the OLD `last_session_id` the next time this effect runs,
    // undoing "start a new chat" immediately.
    //
    // Fix round 1 — this effect's dependency array watches `newChatSeq`, NOT
    // `sessionId`. It used to watch `sessionId`, which broke when
    // `startNewChat()` fired while `sessionId` was ALREADY null (a fresh
    // project with no chat.jsonl yet, or a cross-wire pick before the user's
    // first message): a null→null "change" that React's dependency
    // comparison never sees, so the effect never reran to consume the flag.
    // The flag then survived to the NEXT real trigger — a genuine project
    // switch — and silently suppressed THAT project's real history load.
    // `newChatSeq` is a counter `startNewChat()` bumps unconditionally on
    // every call, so it always changes and the effect always gets a chance
    // to consume the flag before anything else can observe it.
    if (suppressed) return
    // Only seed an EMPTY conversation. Replaying chat.jsonl over a store that
    // already holds a conversation erases the turn the user just watched
    // arrive, because a turn is only persisted once it completes. The store is
    // authoritative while it holds a conversation; disk is the seed for a
    // fresh one. `resetForProjectSwitch` empties it on a real project change,
    // which is what re-arms this.
    //
    // The guard is still live even though the panel no longer remounts on
    // navigation (it is mounted for the app's lifetime inside AssistantDock).
    // This effect re-runs whenever `currentProject` OR `newChatSeq` changes
    // (the latter added for the `startNewChat` guard above) AND on every
    // mount, and the mounts that remain all reach it with a populated store:
    // the dock's ErrorBoundary swapping back to its children after a Retry,
    // HMR in dev, and a project switch whose reset has not landed yet. Do not
    // conclude the early return is dead — ChatPanel.test.tsx's "does not wipe
    // an in-flight turn when the panel is reopened" fails without it.
    if (useChatStore.getState().messages.length > 0) return
    let cancelled = false
    getChatHistory().then((h) => {
      if (cancelled) return
      // Re-check: a turn may have started while the fetch was in flight.
      if (useChatStore.getState().messages.length > 0) return
      const turns = h.turns ?? []
      // Build a flat message list mirroring the SSE event order: each turn
      // contributes a user bubble then an assistant bubble.
      const seeded: typeof messages = []
      let counter = 0
      for (const t of turns) {
        const resumed = t.user ? CONTINUATION_MESSAGE.exec(t.user) : null
        if (resumed) {
          seeded.push({ id: `replay-u-${counter++}`, role: 'system', content: continuationMarker(resumed[2]),
            ts: Math.round((t.ts || 0) * 1000) })
        } else if (t.user) {
          seeded.push({
            id: `replay-u-${counter++}`,
            role: 'user',
            content: t.user,
            origin_project: h.bound_project,
            attachment_file_ids: t.attachment_file_ids,
            ...(t.requires_checked === true || (t.answer_id && t.receipt) ? { requiresChecked: true } : {}),
            ts: Math.round((t.ts || 0) * 1000),
          })
        }
        // Concatenate text blocks; tool_use blocks render as a compact tag.
        let assistantText = ''
        for (const block of (t.assistant || [])) {
          const btype = (block as Record<string, unknown>).type
          if (btype === 'text') {
            assistantText += String((block as Record<string, unknown>).text ?? '')
          } else if (btype === 'tool_use') {
            const name = String((block as Record<string, unknown>).name ?? '?')
            assistantText += `\n[tool: ${name}]`
          }
        }
        // An interrupted turn always gets a bubble, even with no text: the
        // note on it is what explains tools that ran without an answer.
        if (assistantText.trim() || t.interrupted) {
          seeded.push({
            id: `replay-a-${counter++}`,
            role: 'assistant',
            content: assistantText,
            answer_id: t.answer_id,
            receipt: t.receipt,
            origin_project: h.bound_project,
            ts: Math.round((t.ts || 0) * 1000),
            ...(t.interrupted ? { interrupted: t.interrupted_reason || 'unknown' } : {}),
          })
        }
      }
      setMessages(seeded)
      // The server session's workflow step, if it is still resident.
      setWorkflow(h.workflow ?? null)
      // And its goal (issue 17).
      useChatStore.getState().setGoal(h.goal ?? null)
      if (h.last_session_id) {
        setSessionId(h.last_session_id)
      }
      // P28 A3 — the resumed session's binding; the Send gate, the dropdown
      // and the key offer follow it while nothing is picked.
      useChatStore.getState().setBoundProfileId(h.bound_profile_id ?? h.unusable_profile_id ?? null)
      // #20 — the backend detects both of these and reports them exactly
      // once. Dropping them here would make that whole recovery path
      // invisible: the user would see a shorter conversation than they had,
      // or a message of theirs simply missing, with nothing to explain it.
      setHistoryGap(h.history_gap ?? 0)
      setInterruptedTurn(h.pending_turn ?? null)
    }).catch(() => { /* missing chat.jsonl is fine — first time on this project */ })
    return () => { cancelled = true }
  }, [currentProject, newChatSeq, setMessages, setSessionId])

  // Phase D — upload slice + send-attach wiring.
  const uploads = useChatStore((s) => s.uploads)
  const setUploads = useChatStore((s) => s.setUploads)
  const addUpload = useChatStore((s) => s.addUpload)
  const removeUpload = useChatStore((s) => s.removeUpload)
  const attachedFileIds = useChatStore((s) => s.attachedFileIds)
  const toggleAttached = useChatStore((s) => s.toggleAttached)
  const setAttachedFileIds = useChatStore((s) => s.setAttachedFileIds)
  const unseenExportCount = useChatStore((s) => s.unseenExportCount)
  const bumpUnseenExport = useChatStore((s) => s.bumpUnseenExport)
  const clearUnseenExports = useChatStore((s) => s.clearUnseenExports)

  // Hydrate the uploads list whenever a project becomes active. The chip
  // strip mirrors what's on disk so a tab switch doesn't lose previously-
  // uploaded files. We don't auto-attach any of these; only freshly
  // uploaded files default to checked-ON.
  //
  // Also boot-time for every user now that the panel is always mounted — see
  // the note on the chat.jsonl hydration above for why that is accepted here
  // rather than made lazy.
  useEffect(() => {
    if (!currentProject) {
      setUploads([])
      return
    }
    let cancelled = false
    listUploads(currentProject)
      .then((list) => {
        if (cancelled) return
        const slice: UploadMetaUI[] = list.map((m) => ({
          file_id: m.file_id, filename: m.filename, mime: m.mime,
          size: m.size, kind: m.kind, uploaded_at: m.uploaded_at,
          page_count: m.page_count, truncated_to_100_pages: m.truncated_to_100_pages,
        }))
        setUploads(slice)
        // Reset attach selection to ALL freshly-loaded files attached
        // by default — matches the "default-ON" rule in addUpload.
        setAttachedFileIds(slice.map((u) => u.file_id))
      })
      .catch(() => { /* empty / 404 — no uploads yet */ })
    return () => { cancelled = true }
  }, [currentProject, setUploads, setAttachedFileIds])

  // ── File upload primitives ────────────────────────────────────────────
  const fileInputRef = useRef<HTMLInputElement>(null)

  const handleUploadFiles = useCallback(async (files: FileList | File[]) => {
    if (!currentProject) {
      toast.error('Load a project before uploading files.')
      return
    }
    const list = Array.from(files)
    // Phase D polish #2 — only wrap in a batch toast when >1 file is
    // submitted. Single-file uploads keep the existing simple toast path.
    const useBatch = list.length > 1
    const batchId = useBatch ? `batch-${Date.now()}` : null
    const toastIdRef = { current: '' as string }
    const { beginUploadBatch, markUploadRow, endUploadBatch } = useChatStore.getState()
    if (useBatch && batchId) {
      beginUploadBatch(
        batchId,
        list.map((f) => ({ name: f.name, size: f.size })),
      )
      toastIdRef.current = toast.custom(
        (t) => (
          <UploadProgressToast batchId={batchId} toastId={t.id} />
        ),
        {
          id: batchId,
          duration: Infinity,
          position: 'bottom-right',
        },
      ) as string
    }
    // Track row IDs separately so duplicate filenames don't collide with
    // the dedup logic inside beginUploadBatch.
    const rowIds = new Map<File, string>()
    if (useBatch && batchId) {
      const batch = useChatStore.getState().uploadBatches[batchId]
      list.forEach((f, i) => {
        rowIds.set(f, batch?.rows[i]?.rowId ?? f.name)
      })
    }
    for (const file of list) {
      const rowId = rowIds.get(file) ?? file.name
      if (file.size > UPLOAD_MAX_BYTES) {
        if (useBatch && batchId) {
          markUploadRow(batchId, rowId, {
            status: 'failed',
            errorKind: 'file_too_large',
            errorMessage: `${(file.size / (1024 * 1024)).toFixed(1)} MB > 25 MB cap`,
          })
        } else {
          toast.error(
            `${file.name} (${(file.size / (1024 * 1024)).toFixed(1)} MB) ` +
            'exceeds the 25 MB upload cap.',
          )
        }
        continue
      }
      try {
        if (useBatch && batchId) {
          markUploadRow(batchId, rowId, { status: 'uploading' })
        }
        const before = useChatStore.getState().uploads.length
        const meta = await uploadFile(currentProject, file)
        addUpload({
          file_id: meta.file_id, filename: meta.filename,
          mime: meta.mime, size: meta.size, kind: meta.kind,
          uploaded_at: meta.uploaded_at,
          page_count: meta.page_count,
          truncated_to_100_pages: meta.truncated_to_100_pages,
        })
        const after = useChatStore.getState().uploads.length
        if (useBatch && batchId) {
          markUploadRow(batchId, rowId, { status: 'ok' })
        } else if (after > before) {
          toast.success(`Uploaded ${meta.filename}`)
        } else {
          toast(`${meta.filename} already attached`, { icon: 'ℹ️' })
        }
      } catch (err) {
        const detail = (err as UploadError).detail
        const kind = detail?.error_kind ?? 'upload_failed'
        const message = detail?.message ?? (err as Error).message
        if (useBatch && batchId) {
          markUploadRow(batchId, rowId, {
            status: 'failed',
            errorKind: kind,
            errorMessage: message,
          })
        } else {
          toast.error(`${file.name}: ${kind} — ${message}`)
        }
      }
    }
    if (useBatch && batchId) {
      // Tear down the batch + dismiss the toast after a brief delay so the
      // user sees the final state before it disappears. Failed-row batches
      // hang around longer so the user can read the error_kind.
      const batchAfter = useChatStore.getState().uploadBatches[batchId]
      const anyFailed = batchAfter?.rows.some((r) => r.status === 'failed') ?? false
      window.setTimeout(() => {
        toast.dismiss(toastIdRef.current)
        endUploadBatch(batchId)
      }, anyFailed ? 8000 : 3000)
    }
  }, [currentProject, addUpload])

  const onClickFilePicker = useCallback(() => {
    fileInputRef.current?.click()
  }, [])

  const onFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (files && files.length > 0) {
      handleUploadFiles(files)
    }
    // Reset the input so re-selecting the same file fires onChange.
    e.target.value = ''
  }, [handleUploadFiles])

  const handlePasteFromClipboard = useCallback(async () => {
    if (!navigator.clipboard?.read) {
      toast.error('Clipboard read API not available in this browser.')
      return
    }
    try {
      const items = await navigator.clipboard.read()
      for (const item of items) {
        // Prefer image types; PDF is rarely in the clipboard but accept it
        // when present.
        const imgType = item.types.find(
          (t) => t === 'image/png' || t === 'image/jpeg' || t === 'image/webp',
        )
        const pdfType = item.types.find((t) => t === 'application/pdf')
        const pickType = imgType ?? pdfType
        if (!pickType) {
          toast('Clipboard has no image or PDF — paste text with Ctrl+V.', { icon: 'ℹ️' })
          continue
        }
        const blob = await item.getType(pickType)
        const ts = Date.now()
        const ext = pickType.split('/').pop() || 'bin'
        const file = new File([blob], `pasted-${ts}.${ext}`, { type: pickType })
        await handleUploadFiles([file])
      }
    } catch (err) {
      toast.error(`Paste failed: ${(err as Error).message}`)
    }
  }, [handleUploadFiles])

  // ── Drag-drop overlay state ───────────────────────────────────────────
  //
  // Phase D polish #5 — silently disabled on coarse-pointer (touch) devices
  // where drag-drop from the OS file picker doesn't fire `dragenter`
  // anyway. The touch-hint banner below points users at the file-picker
  // and paste buttons instead.
  const isCoarsePointer = useIsCoarsePointer()
  const [dragActive, setDragActive] = useState(false)
  // dwellTimerRef debounces dragLeave so a quick child-element traversal
  // doesn't flicker the overlay off-and-on.
  const dragLeaveTimerRef = useRef<number | null>(null)
  const onDragEnter = useCallback((e: React.DragEvent) => {
    if (isCoarsePointer) return
    if (!e.dataTransfer?.types?.includes('Files')) return
    e.preventDefault()
    if (dragLeaveTimerRef.current != null) {
      clearTimeout(dragLeaveTimerRef.current)
      dragLeaveTimerRef.current = null
    }
    setDragActive(true)
  }, [isCoarsePointer])
  const onDragOver = useCallback((e: React.DragEvent) => {
    if (isCoarsePointer) return
    if (!e.dataTransfer?.types?.includes('Files')) return
    e.preventDefault()
    e.dataTransfer.dropEffect = 'copy'
  }, [isCoarsePointer])
  const onDragLeave = useCallback((e: React.DragEvent) => {
    if (isCoarsePointer) return
    e.preventDefault()
    // Short dwell guard — 80ms is enough for child-element traversal to
    // settle without the user noticing.
    dragLeaveTimerRef.current = window.setTimeout(() => {
      setDragActive(false)
      dragLeaveTimerRef.current = null
    }, 80) as unknown as number
  }, [isCoarsePointer])
  const onDrop = useCallback((e: React.DragEvent) => {
    if (isCoarsePointer) return
    e.preventDefault()
    setDragActive(false)
    if (dragLeaveTimerRef.current != null) {
      clearTimeout(dragLeaveTimerRef.current)
      dragLeaveTimerRef.current = null
    }
    const files = e.dataTransfer?.files
    if (files && files.length > 0) {
      handleUploadFiles(files)
    }
  }, [isCoarsePointer, handleUploadFiles])

  // Phase D polish #5 — one-time touch hint above the prompt area.
  // Persists dismissal in localStorage so a returning user doesn't see it
  // every visit. Auto-dismisses 5 s after first paint.
  const [touchHintVisible, setTouchHintVisible] = useState(false)
  useEffect(() => {
    if (!isCoarsePointer) return
    if (readPref('chat:touchHintShown') === '1') return
    setTouchHintVisible(true)
    const timer = window.setTimeout(() => {
      setTouchHintVisible(false)
      writePref('chat:touchHintShown', '1')
    }, 5000)
    return () => clearTimeout(timer)
  }, [isCoarsePointer])
  const dismissTouchHint = useCallback(() => {
    setTouchHintVisible(false)
    writePref('chat:touchHintShown', '1')
  }, [])

  const onDeleteChip = useCallback(async (fileId: string, filename: string) => {
    if (!currentProject) return
    try {
      await deleteUpload(currentProject, fileId)
      removeUpload(fileId)
      toast.success(`Deleted ${filename}`)
    } catch (err) {
      toast.error(`Delete failed: ${(err as Error).message}`)
    }
  }, [currentProject, removeUpload])

  // Detect agent-exported uploads that appeared since the last list
  // hydration → bump the unseen-export counter. The user "acknowledges"
  // an export by clicking the chip strip header (clearUnseenExports).
  const knownExportIdsRef = useRef<Set<string>>(new Set())
  useEffect(() => {
    const current = new Set(
      uploads.filter((u) => u.kind === 'agent_export').map((u) => u.file_id),
    )
    let fresh = 0
    for (const id of current) {
      if (!knownExportIdsRef.current.has(id)) fresh += 1
    }
    // Only fire AFTER initial hydration — we don't want to bump on the
    // first listUploads result that surfaces files from a previous session.
    if (knownExportIdsRef.current.size > 0) {
      for (let i = 0; i < fresh; i++) bumpUnseenExport()
    }
    knownExportIdsRef.current = current
  }, [uploads, bumpUnseenExport])

  const [input, setInput] = useState('')
  // P22: another panel (e.g. the EH panel's "Ask the assistant") seeds the
  // composer; the text is shown for the user to send, never auto-sent.
  const composerSeed = useChatStore((st) => st.composerSeed)
  useEffect(() => {
    if (!composerSeed) return
    // Never overwrite an unsent draft: the request goes below it.
    setInput((prev) => (prev.trim() ? `${prev}\n\n${composerSeed}` : composerSeed))
    useChatStore.getState().seedComposer(null)
    requestAnimationFrame(() => textareaRef.current?.focus())
  }, [composerSeed])
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  // Whether the pending composer text arrived by voice. `speech.listening` is
  // not a substitute: the mic is stopped before the send fires (Enter stops
  // dictation), so by the time we build the request it always reads false.
  // Cleared on a manual keystroke and after every send, so "I dictated, then
  // rewrote it by hand" counts as typed — which matches what the user did
  // last, and is the safer default for a feature that decides whether the
  // machine talks out loud.
  const dictatedRef = useRef(false)
  // Whether the turn currently in flight was dictated. Separate from
  // `dictatedRef`, which describes the COMPOSER and is cleared by the send —
  // by the time the answer lands, the composer has been empty for a while.
  const voiceTurnRef = useRef(false)
  // Run progress slice 6: a run of mine that ends adds one muted line here, spoken in a voice turn.
  useRunChatLine(useCallback(() => voiceTurnRef.current, []))

  const onSpeechFinal = useCallback((text: string) => {
    dictatedRef.current = true
    setInput((prev) => {
      const el = textareaRef.current
      const start = el?.selectionStart ?? prev.length
      const end = el?.selectionEnd ?? prev.length
      const next = insertAtCursor(prev, start, end, text, { padSpace: true })
      requestAnimationFrame(() => {
        const ta = textareaRef.current
        if (!ta) return
        ta.focus()
        ta.setSelectionRange(next.selectionStart, next.selectionEnd)
      })
      return next.value
    })
  }, [])

  const [dictationLanguage, setDictationLanguage] = useState('auto')
  const speech = useSpeechToText({
    enabled: !streaming,
    language: dictationLanguage === 'auto' ? (navigator.language || 'en-US') : dictationLanguage,
    onFinal: onSpeechFinal,
    onError: (msg) => toast.error(msg),
  })

  // Stop the mic across project switches and while a turn is streaming.
  useEffect(() => {
    speech.stop()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only react to project identity
  }, [currentProject])

  // Stop dictation when the dock collapses.
  //
  // This replaces a guarantee the branch removed. While ChatPanel was the
  // 'chat' SlidePanel, closing it unmounted the panel and useSpeechToText's
  // `useEffect(() => () => stop(), [stop])` turned the microphone off. The
  // panel is now deliberately never unmounted, so that cleanup no longer
  // fires — and SpeechSession sets `continuous = true` with an `onend`
  // auto-restart, so the session runs indefinitely once started.
  //
  // What made it serious rather than untidy: the mic button's active state
  // and the interim-transcript line are both inside the dock's `hidden` body,
  // so a user who starts dictating, collapses the dock and walks away gets no
  // in-app signal at all that the microphone is still recording. The OS
  // indicator is the only remaining cue, and it is weakest in the packaged
  // WKWebView build.
  //
  // STOP, not disable. `enabled` stays `!streaming`, so expanding the dock
  // again and clicking the mic works exactly as before — this ends the
  // current session, it does not make dictation unavailable while collapsed.
  useEffect(() => {
    if (!assistantDockOpen) speech.stop()
  }, [assistantDockOpen, speech.stop])

  useEffect(() => {
    if (!speech.listening) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        speech.stop()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [speech.listening, speech.stop])

  // Prompt-area height: user-resizable via the top drag handle, persisted to
  // localStorage so it survives page reloads. The min/max guardrails keep the
  // panel usable even if a careless drag would shrink it to 0 or grow it past
  // the message list.
  const PROMPT_MIN_H = 60
  const PROMPT_MAX_H = 360
  const PROMPT_DEFAULT_H = 88
  const [promptHeight, setPromptHeight] = useState<number>(() => {
    const stored = Number(readPref('chat:promptHeight') || NaN)
    return Number.isFinite(stored) && stored >= PROMPT_MIN_H && stored <= PROMPT_MAX_H
      ? stored
      : PROMPT_DEFAULT_H
  })
  useEffect(() => {
    writePref('chat:promptHeight', String(promptHeight))
  }, [promptHeight])
  const dragStartRef = useRef<{ y: number; h: number } | null>(null)
  const onDragStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    dragStartRef.current = { y: e.clientY, h: promptHeight }
    const onMove = (ev: MouseEvent) => {
      const s = dragStartRef.current
      if (!s) return
      // Mouse moves DOWN → prompt shrinks; UP → prompt grows. The drag handle
      // lives at the prompt's TOP edge, so the inverse mapping is correct.
      const next = Math.max(PROMPT_MIN_H, Math.min(PROMPT_MAX_H, s.h - (ev.clientY - s.y)))
      setPromptHeight(next)
    }
    const onUp = () => {
      dragStartRef.current = null
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }, [promptHeight])

  // Lock-to-bottom autoscroll: only follow new messages when the user is
  // already near the bottom. Scrolling up mid-stream must not yank the view
  // back down on every token/tool batch.
  const [stickToBottom, setStickToBottom] = useState(true)
  const [showJumpLatest, setShowJumpLatest] = useState(false)
  const messagesScrollRef = useRef<HTMLDivElement | null>(null)
  const pendingTokenForScroll = useChatStore((s) => s.pending?.confirmation_token ?? null)

  // Scroll only the transcript. scrollIntoView also scrolls hidden ancestors,
  // which can shift the narrow workbench horizontally during card updates.
  const scrollTranscriptToEnd = useCallback(() => {
    const transcript = messagesScrollRef.current
    transcript?.scrollTo({ top: transcript.scrollHeight, behavior: 'smooth' })
  }, [])

  const scrollToLatest = useCallback(() => {
    setStickToBottom(true)
    setShowJumpLatest(false)
    scrollTranscriptToEnd()
  }, [scrollTranscriptToEnd])

  const onMessagesScroll = useCallback(() => {
    const el = messagesScrollRef.current
    if (!el) return
    const nearBottom = isNearBottom(el, 80)
    setStickToBottom(nearBottom)
    if (nearBottom) setShowJumpLatest(false)
  }, [])

  // `assistantDockOpen` is a dependency, not just a read, because of
  // AssistantDock: while the dock is collapsed this panel sits under a
  // `display:none` ancestor (kept mounted so a streaming turn survives the
  // collapse — see AssistantDock.tsx), and an element with no layout box
  // cannot be scrolled. Transcript scroll calls that land while collapsed are
  // silent no-ops in a real browser (not just jsdom), and none of the other
  // deps here change on an expand-only click, so without this the effect
  // would never re-run and the transcript could sit scrolled to wherever it
  // last had layout — "ask a question, collapse, the answer streams in,
  // expand" would land on stale scroll position instead of the latest token.
  //
  // This does not override a deliberate scroll-up: `stickToBottom` already
  // gates the branch below, and nothing here touches it. Collapsing hides
  // the scroll container, so the user cannot fire onMessagesScroll while
  // it's hidden — whatever `stickToBottom` was at collapse time is exactly
  // what it still is on expand, and the existing if/else already respects
  // it (bottom-follow if they were following, only the "jump to latest"
  // affordance if they'd scrolled up). Expanding just gives the same
  // decision a chance to actually run once there's a box to scroll.
  useEffect(() => {
    if (stickToBottom) {
      scrollTranscriptToEnd()
      setShowJumpLatest(false)
    } else {
      setShowJumpLatest(true)
    }
  }, [messages.length, pendingTokenForScroll, stickToBottom, assistantDockOpen, scrollTranscriptToEnd])

  // Frame handler — translates SSE frames into chatStore updates.
  const handleFrame = useCallback((frame: ChatFrame) => {
    switch (frame.event) {
      case 'session_init': {
        const d = _frame_data<SessionInitFrame>(frame)
        const requested = assuranceRef.current.requested === true
        if (requested && (d.assurance?.version !== 1 || d.assurance.mode !== 'strict'
          || d.assurance.state !== 'checking' || typeof d.turn_id !== 'string' || !d.turn_id || d.turn_id.length > 128
          || typeof d.session_id !== 'string' || !d.session_id || d.session_id.length > 128 || assuranceRef.current.turnId)) {
          streamGenerationRef.current += 1
          assuranceRef.current = { strict: true, requested: true, text: '', approved: null,
            completed: true, project: null }
          voiceTurnRef.current = false
          setError({ error_kind: 'assurance_publication_failed',
            message: 'The server did not acknowledge the requested answer checks. No answer was shown.' })
          closeStream()
          break
        }
        assuranceRef.current = {
          strict: d.assurance?.mode === 'strict', text: '', approved: null,
          requested,
          turnId: d.turn_id, sessionId: d.session_id,
          project: useUIStore.getState().currentProject, completed: false,
        }
        setSessionId(d.session_id)
        if (d.assurance?.mode === 'strict') {
          // Server-required checking survives on the closed surface too.
          // This policy hint is never approval or checked evidence.
          const rows = useChatStore.getState().messages
          let lastUser = -1
          rows.forEach((m, i) => { if (m.role === 'user') lastUser = i })
          useChatStore.setState({ messages: rows.map((m, i) => i === lastUser ? { ...m, requiresChecked: true } : m) })
        }
        {
          const a = d.assurance
          const turnCheck = a?.version === 1 && a.mode === 'legacy' && a.state === 'unvalidated' ? 'unchecked'
            : a?.version === 1 && (a.mode === 'strict' || a.mode === 'pilot') && a.state === 'checking' ? 'checking'
            : undefined
          if (turnCheck) {
            const rows = useChatStore.getState().messages
            let lastUser = -1
            rows.forEach((m, i) => { if (m.role === 'user') lastUser = i })
            if (lastUser >= 0) useChatStore.setState({ messages: rows.map((m, i) => i === lastUser ? { ...m, turnCheck } : m) })
          }
        }
        // A new turn answers (or moves past) any Choice card still showing.
        setChoice(null)
        // P28 A3 — the frame names the profile the session is bound to. Kept
        // as the session's binding (the gate and the dropdown follow it), and
        // still never copied into `profileId` (see below).
        if (d.profile_id) useChatStore.getState().setBoundProfileId(d.profile_id)
        // The dropdown's fallback display (`profileId ?? active_profile_id`)
        // is only as fresh as its last fetch — refetch on every new session
        // so an admin's `set_active_profile` elsewhere, or a prior turn's A8
        // fallback, shows up without the user having to reopen the panel.
        // Deliberately NOT `setProfileId(d.profile_id)`: the store's selector
        // stays `null` (follow-the-server) unless the user picks one.
        qc.invalidateQueries({ queryKey: CHAT_PROFILES_QUERY_KEY })
        break
      }
      case 'token': {
        const d = _frame_data<TokenFrame>(frame)
        if (assuranceRef.current.strict) {
          const state = assuranceRef.current
          if (!state.completed && state.approved && typeof d.delta === 'string') {
            if (state.text.length + d.delta.length > 65536) {
              state.approved = null
              state.text = ''
            } else state.text += d.delta
          }
          break
        }
        // Accumulate into the active assistant bubble instead of spawning
        // one bubble per delta — keeps the message list readable when
        // Sonnet streams 2k tokens of output.
        appendTokenDelta(d.delta, streamProjectRef.current)
        break
      }
      case 'thinking': {
        if (assuranceRef.current.strict) break
        const d = _frame_data<ThinkingFrame>(frame)
        appendThinkingDelta(d.delta)
        break
      }
      case 'answer_approved': {
        const state = assuranceRef.current
        if (!state.strict || state.completed) break
        const approved = parseApproval(frame.data)
        if (!approved || state.approved || !state.turnId || approved.turn_id !== state.turnId) {
          state.approved = null
          state.completed = true
          state.text = ''
          break
        }
        state.approved = approved
        break
      }
      case 'answer_progress': {
        if (!assuranceRef.current.strict) break
        const state = assuranceRef.current
        if (state.turnId && frame.data.turn_id !== state.turnId) break
        if (frame.data.version === 1 && frame.data.stage === 'checking_claims' && frame.data.status === 'running') {
          appendMessage({ role: 'system', content: 'Checking answer against project evidence.' })
        }
        break
      }
      case 'model_fallback': {
        // A8 — the active profile hit a persistent rate limit and the
        // backend retried once on its declared fallback model. Previously
        // silently DROPPED by this switch's missing `default` — the turn
        // would just finish on a different model with no visible reason.
        const d = _frame_data<ModelFallbackFrame>(frame)
        appendMessage({
          role: 'system',
          content: `${d.from_model} → ${d.to_model} (${d.reason.replace(/_/g, ' ')})`,
        })
        break
      }
      case 'tool_preparing': {
        // Model opened a tool_use block; args may still be streaming (and are
        // not shown as tokens). Without this the UI looks stuck after prose.
        const d = _frame_data<{ tool_name: string; tool_use_id: string }>(frame)
        appendMessage({
          role: 'tool',
          content: `… preparing ${d.tool_name}`,
          tool_use_id: d.tool_use_id, tool_name: d.tool_name,
        })
        break
      }
      case 'tool_request': {
        const d = _frame_data<{ tool_name: string; tool_use_id: string; safety_tier?: string }>(frame)
        // Remember the tier for the completion frame — `tool_result` doesn't
        // carry it. Consumed (and cleared) by tool_result / tool_error below.
        if (d.tool_use_id) toolTierRef.current.set(d.tool_use_id, d.safety_tier ?? '')
        appendMessage({
          role: 'tool',
          content: `→ ${d.tool_name}`,
          tool_use_id: d.tool_use_id, tool_name: d.tool_name,
        })
        break
      }
      case 'tool_pending_confirmation': {
        const d = _frame_data<ToolPendingFrame>(frame)
        setPending({
          tool_use_id: d.tool_use_id,
          tool_name: d.tool_name,
          args: d.args,
          safety_tier: d.safety_tier,
          confirmation_token: d.confirmation_token,
          ttl_seconds: d.ttl_seconds,
          expires_at_epoch_ms: Date.now() + d.ttl_seconds * 1000,
          edit_card: d.edit_card,
          sweep_card: d.sweep_card,
          repeat_card: d.repeat_card,
          workbook_card: d.workbook_card,
          step_card: d.step_card,
          fetch_card: d.fetch_card,
          change_set: d.change_set,
          open_project: d.open_project,
          external: d.external,
        })
        // LC-47: the receipt names each row as the card did.
        const set = changeSetOf(d.change_set)
        if (set) {
          changeSetRef.current = {
            labels: Object.fromEntries(set.items.map(i => [i.tool_use_id, changeSetItemLabel(i)])), reasons: {},
            token: d.confirmation_token,
          }
        }
        break
      }
      case 'change_set_receipt': {
        const receipt = changeSetReceiptOf(_frame_data<unknown>(frame))
        const { labels, reasons, token } = changeSetRef.current
        changeSetRef.current = { labels: {}, reasons: {}, token: '' }
        const card = useChatStore.getState().pending
        // Cancel all, the card's own timeout and Stop each withdrew this card and said their line already.
        if (!receipt || (token && useChatStore.getState().messages.some(m => m.change_set_receipt?.token === token))) break
        // A set the server settled on its own (timed out, withdrawn) takes its card with it.
        if (card?.change_set !== undefined) setPending(null)
        appendMessage({ role: 'tool', content: changeSetReceiptText(receipt),
          change_set_receipt: { receipt, labels, reasons } })
        break
      }
      case 'tool_progress': {
        const d = _frame_data<ToolProgressFrame>(frame)
        if (d.tool_use_id) {
          appendToolProgress(d.tool_use_id, { kind: d.kind, line: d.line })
        }
        break
      }
      case 'tool_result': {
        const d = _frame_data<{ tool_name: string; tool_use_id: string; result?: unknown }>(frame)
        // The chat-staleness fix: a completed tool whose tier is not `read`
        // may have changed any component, and the caches MUST follow — a
        // stale row here is spread into the user's next manual PUT and the
        // backend's remove+add cycle silently reverts the agent's work.
        // Tier-keyed blanket per ruling 2 (asset-write-chokepoint plan); an
        // unseen tool_use_id resolves to undefined and isMutatingTier fails
        // SAFE (a spurious refetch beats a silent revert).
        {
          const tier = toolTierRef.current.get(d.tool_use_id)
          toolTierRef.current.delete(d.tool_use_id)
          if (isMutatingTier(tier)) {
            invalidateAssetQueries(qc, useUIStore.getState().currentProject)
          }
        }
        appendMessage({
          role: 'tool',
          content: (() => {
            const metadata = (d.result as { _assurance?: { outcome?: string } } | undefined)?._assurance
            if (metadata || assuranceRef.current.strict) {
              const outcome = assuranceRef.current.navigationCompleted?.has(d.tool_use_id) ? 'completed' : metadata?.outcome ?? 'uncertain'
              return `${outcome === 'completed' ? '✓' : '…'} ${d.tool_name} (${outcome})`
            }
            // Issue 04 (S1b): the backend's identity-checked job outcome, not a blanket ✓.
            const outcome = toolOutcomeOf(d.result, d.tool_name)
            return outcome ? toolOutcomeLine(d.tool_name, outcome) : `✓ ${d.tool_name}`
          })(),
          // Checked artifacts/task projections are not implemented in this pilot.
          tool_result: assuranceRef.current.strict ? undefined : d.result,
          tool_use_id: d.tool_use_id, tool_name: d.tool_name,
          origin_project: streamProjectRef.current,
        })
        // Issue 11 — foreground solve handoff: subscribe to the detached
        // progress ring so PHASE/VALIDATION lines keep arriving after the
        // turn SSE closes. Same tool_progress frames as an in-turn bridge.
        {
          const result = d.result as { detached_progress?: unknown } | undefined
          if (result?.detached_progress === true) {
            const sid = useChatStore.getState().sessionId
            if (sid) {
              stopProgressObserver()
              const toolUseId = d.tool_use_id
              const originProject = streamProjectRef.current
              setMonitorLine({ toolUseId, state: 'monitoring' })
              progressCleanupRef.current = createResumableProgressStream(
                sid,
                (progressFrame) => {
                  if (progressFrame.event === 'job_snapshot') {
                    // A gap in the stream: the server sent where things stand now.
                    setMonitorLine((line) => (line && line.toolUseId === toolUseId
                      ? { ...line, note: MONITOR_WORDS.caughtUp } : line))
                    return
                  }
                  if (progressFrame.event === 'job_terminal') {
                    void refreshIfStillCurrent(
                      qc, (progressFrame.data as { job?: TerminalJobView | null }).job ?? null,
                      originProject,
                    )
                    return
                  }
                  if (progressFrame.event !== 'tool_progress') return
                  const p = progressFrame.data as {
                    tool_use_id?: string; kind?: string; line?: string
                  }
                  if (p.tool_use_id && typeof p.kind === 'string' && typeof p.line === 'string') {
                    useChatStore.getState().appendToolProgress(
                      p.tool_use_id, { kind: p.kind, line: p.line },
                    )
                  }
                },
                (end) => {
                  setMonitorLine((line) => (line && line.toolUseId === toolUseId
                    ? { ...line, state: end === 'gave_up' ? 'lost' : 'ended' } : line))
                },
              )
            }
          }
        }
        break
      }
      case 'tool_error': {
        const d = _frame_data<ToolErrorFrame>(frame)
        // Same invalidation as tool_result: a FAILED mutating tool may have
        // partially applied before raising, and serving the pre-attempt cache
        // as truth is the same staleness this fix exists to close.
        if (d.tool_use_id) {
          const tier = toolTierRef.current.get(d.tool_use_id)
          toolTierRef.current.delete(d.tool_use_id)
          if (isMutatingTier(tier)) {
            invalidateAssetQueries(qc, useUIStore.getState().currentProject)
          }
        }
        showIfReplaced(d.error_kind)
        // v4-MAJOR-1 / v4-MINOR-1 / v6-F1 + Phase D upload errors — route
        // structured error_kinds into the ErrorBanner so the user sees a
        // typed banner instead of a gray tool-line buried in the message list.
        // Issue 04 S4a: a denied line already gives these kinds' reason, and
        // their banners offer no action (no retry, settings or re-approve).
        const deniedLine = d._outcome && typeof d._outcome === 'object'
          && (d._outcome as { outcome?: unknown }).outcome === 'denied'
        if (TOOL_ERROR_BANNER_KINDS.has(d.error_kind) && !(deniedLine && DENIED_LINE_ONLY_KINDS.has(d.error_kind))) {
          setError({ error_kind: d.error_kind, message: d.message })
        }
        {
          // Generic tool_error used to show only the kind label, which hid the
          // real reason (e.g. Pydantic "bus Field required" on partial updates).
          const detail = (d.message || '').trim()
          const short =
            detail.length > 160 ? `${detail.slice(0, 157)}…` : detail
          // Issue 04 S4a: a refusal's `_outcome` (denied, with its kind) drives
          // the tool line as a result's does; without one, the ✗ line stays.
          // SC-07 S5a (UX R4): a 3D site apply whose outcome is unknown says so in words and
          // offers one status check (AssistantResultCard), never an apply again.
          const sceneUnknown = d.error_kind === SCENE_APPLY_OUTCOME_UNKNOWN
          const outcomeBlock = d._outcome && typeof d._outcome === 'object' ? { _outcome: d._outcome } : undefined
          // SCU 05 L4 (UX (58) 9): a refused live lookup gets its card in the result slot.
          const fetchRefused = d.tool_name === 'live_fetch_tariff' && d.error_kind.startsWith('live_fetch_')
          const tool_result = sceneUnknown ? { ...outcomeBlock, [SCENE_UNKNOWN_KEY]: true }
            : fetchRefused ? { ...outcomeBlock, live_fetch_refused: d.error_kind } : outcomeBlock
          const outcome = outcomeBlock && d.tool_name ? toolOutcomeOf(outcomeBlock, d.tool_name) : null
          const why = outcome ? refusalDetail(short, d.error_kind) : null
          // LC-47 (UX C6): a change-set row's reason goes on its row of the receipt.
          if (d.tool_use_id && d.tool_use_id in changeSetRef.current.labels) {
            const reason = refusalDetail(short, d.error_kind)
            if (reason) changeSetRef.current.reasons[d.tool_use_id] = reason.replace(/\.$/, '')
          }
          appendMessage({
            role: 'tool',
            content: outcome && d.tool_name
              ? `${toolOutcomeLine(d.tool_name, outcome)}${why ? `\n${why}` : ''}`
              : sceneUnknown
              ? `✗ ${TOOL_OUTCOME_DENIED_DETAIL_WORDS[SCENE_APPLY_OUTCOME_UNKNOWN]}`
              // pvr 10 (UX #1213): a kind with fixed words never shows its kind or the model's message.
              : fetchRefused
              ? '✗ Live lookup refused'
              : Object.prototype.hasOwnProperty.call(TOOL_OUTCOME_DENIED_DETAIL_WORDS, d.error_kind)
              ? `✗ ${d.tool_name ?? '?'} — ${TOOL_OUTCOME_DENIED_DETAIL_WORDS[d.error_kind]}`
              : short
              ? `✗ ${d.tool_name ?? '?'} — ${d.error_kind}: ${short}`
              : `✗ ${d.tool_name ?? '?'} — ${d.error_kind}`,
            tool_use_id: d.tool_use_id, tool_name: d.tool_name,
            ...(outcome || sceneUnknown || fetchRefused ? { tool_result, origin_project: streamProjectRef.current } : {}),
          })
        }
        break
      }
      case 'workflow_state': {
        const d = _frame_data<{ workflow: WorkflowState | null }>(frame)
        setWorkflow(d.workflow ?? null)
        break
      }
      case 'goal_state': {
        // Issue 17. A round starting (rounds_used went up while active) gets
        // a marker in the transcript, which also starts the round's own
        // assistant bubble.
        const d = _frame_data<{ goal: GoalState | null }>(frame)
        const prev = useChatStore.getState().goal
        const next = d.goal ?? null
        if (next && next.phase === 'active' && next.rounds_used > (prev?.rounds_used ?? 0)) {
          appendMessage({ role: 'system', content: `Goal: round ${next.rounds_used} of ${next.max_rounds}` })
        }
        useChatStore.getState().setGoal(next)
        break
      }
      case 'choice_request': {
        const d = _frame_data<ChoiceRequestFrame>(frame)
        setChoice({
          ...(assuranceRef.current.strict ? { requiresChecked: true } : {}),
          tool_use_id: d.tool_use_id,
          title: d.title,
          question: d.question,
          options: Array.isArray(d.options) ? d.options : [],
          allow_free_text: d.allow_free_text !== false,
          multi_select: d.multi_select === true,
          detail: typeof d.detail === 'string' && d.detail.trim() ? d.detail : null,
          intent: d.intent === 'plan_review' ? 'plan_review' : 'choice',
        })
        break
      }
      case 'ui_event': {
        const d = _frame_data<{
          acknowledgement?: NavigationAcknowledgement
          tool_use_id?: string
          kind?: string
          panel_id?: string
          results_tab?: string
          bottom_tab?: string
          compare_rail?: boolean
          compare_a?: string
          compare_b?: string
          compare_tab?: string
          component_class?: string
          name?: string
          snapshot_index?: number
          canvas_view?: string
          guided_step?: string; panel_section?: string
          snapshot_iso?: string
          period?: number | null
          category?: string
          metrics?: string[]
          mode?: 'chronological' | 'duration' | 'monthly' | string
          chart?: boolean
          run_id?: string
          section?: string
          baseline_run_id?: string
          status?: string
          fingerprint?: string
          evidence_available?: boolean
        }>(frame)
        try {
          if (!applyUiNavigate(d, streamNavigationEpoch.current, { fromModelTurn: true })) break
          // The run view's read, when already cached, names a past run by its start time.
          const runView = d.kind === 'open_run_result' && d.run_id
            ? qc.getQueryData<Awaited<ReturnType<typeof resultsEvidenceApi.run>>>(
              nk(useUIStore.getState().currentProject, 'run-view', d.run_id, undefined, undefined))
            : undefined
          const shownLine = navigationAnnouncement(d,
            runView?.binding.run_id === d.run_id ? runView?.data.started_at ?? null : null)
          if (shownLine) useChatAnnouncer.getState().announce(shownLine)
          // SC-07 S5b R6: Site 3D says "Opened" only on its ACK; with none issued
          // (no network open, GK B V3) it cannot be confirmed.
          const siteNav = isSite3dNavigate(d) && d.tool_use_id ? d.tool_use_id : null
          const setSiteNav = (state: Site3dOpenState) => { if (siteNav) setSite3dOpen(s => ({ ...s, [siteNav]: state })) }
          setSiteNav(d.acknowledgement ? 'pending' : 'unconfirmed')
          // LC-03: every turn's source-bound navigation is acknowledged, so an
          // ordinary answer can say "showing" only for data actually shown.
          if (d.acknowledgement) {
            const expected = d.acknowledgement
            const state = assuranceRef.current
            acknowledgeMountedView(expected, () => assuranceRef.current === state
              && streamGenerationRef.current === expected.binding_generation
              && useUIStore.getState().currentProject === expected.project_name
              && streamNavigationEpoch.current === navigationEpoch(), () => {
              if (!d.tool_use_id) return
              setSiteNav('opened')
              state.navigationCompleted ??= new Set()
              state.navigationCompleted.add(d.tool_use_id)
              useChatStore.setState(s => ({ messages: s.messages.map(m =>
                m.role === 'tool' && m.tool_use_id === d.tool_use_id
                  ? { ...m, content: '✓ ui_open_panel (completed)' } : m) }))
            }, () => setSiteNav('unconfirmed'))
          }
        } catch (e) {
          console.warn('ui_event apply failed', e)
        }
        break
      }
      case 'project_rebound': {
        // The agent dispatched a tool that legitimately changed the
        // backend's active project (activate_project / load_project /
        // save_project_as / rename_project / restore_project_snapshot /
        // create_project_from_template / import_project_bundle).
        // Mirror the change into uiStore.currentProject so the autosave
        // loop's `expect=<name>` matches the backend's binding —
        // otherwise the next autosave 409s with "Backend network is
        // bound to project X, not Y" (incident 2026-06-08).
        // Also covers unbound → open: set name + refresh lifecycle roots
        // so the canvas / StatusBar pick up the newly activated project
        // (backend already activated; do NOT call switchToProject again).
        const d = _frame_data<{ from: string | null; to: string | null; via_tool: string }>(frame)
        if (d.to && d.to !== useUIStore.getState().currentProject) {
          const ui = useUIStore.getState()
          const leaving = ui.currentProject
          ui.setCurrentProject(d.to)
          ui.setProjectName(d.to)
          ui.touchTab(d.to)
          // P32 (D-8 = (a), deferred spec §7.1): a project the assistant
          // CREATED is a new project for G4 — an implicit mode starts Guided;
          // an explicit choice is kept (the rule is inside
          // noteNewProjectCreated). After setCurrentProject, so the §3.7
          // pruning sees the project. A save or an open is not a new project;
          // a network import unbinds (`to: null`) and creates none.
          if (d.via_tool === 'create_project_from_template') ui.noteNewProjectCreated('template')
          else if (d.via_tool === 'import_project_bundle') ui.noteNewProjectCreated('file')
          qc.invalidateQueries({ queryKey: nk(d.to, 'meta') })
          qc.invalidateQueries({ queryKey: nk(d.to, 'simulationStatus') })
          qc.invalidateQueries({ queryKey: nk(d.to, 'snapshots') })
          // P28 (P32 gate N6): in auth mode the edit lock moves with the
          // rebind, as in `switchToProject` — release the old project's lock,
          // claim the new one's, read-only if another user holds it. Without
          // this the tab kept heart-beating the old lock and edited the new
          // project holding none. A no-op without auth.
          void moveProjectLock(leaving, d.to)
          toast(`Active project: ${d.to}`, { icon: '🔀' })
        } else if (d.to == null && useUIStore.getState().currentProject != null) {
          // A network import (`import_network_nc`, `import_csv_bundle`,
          // `import_excel`, `import_matpower`) replaced the backend's network
          // with an UNBOUND draft (P27a gate finding 3). Keeping the old name
          // would be wrong twice over: the tab would show a project the
          // backend no longer holds, and the save identity guard lets an
          // unbound network through, so the next autosave would write the
          // import over the old project's folder. Show the unbound state
          // instead — Save asks for a name, as for any new network.
          const was = useUIStore.getState().currentProject
          useUIStore.getState().setCurrentProject(null)
          // P28 (N6): the tab no longer edits `was` — give its lock back.
          void moveProjectLock(was, null)
          qc.invalidateQueries({ queryKey: nk(null, 'meta') })
          qc.invalidateQueries({ queryKey: nk(null, 'simulationStatus') })
          qc.invalidateQueries({ queryKey: nk(null, 'snapshots') })
          toast(`The assistant replaced the network — it is no longer “${was}” and is not saved to a project yet. Save it under a name to keep it.`,
            { icon: '🔀' })
        }
        // Render a small tool-line so the conversation explains what
        // happened.
        appendMessage({
          role: 'tool',
          content: `🔀 active project: ${d.from ?? '(unbound)'} → ${d.to ?? '(unbound)'}`,
        })
        break
      }
      case 'turn_done': {
        const d = _frame_data<TurnDoneFrame>(frame)
        const state = assuranceRef.current
        if (state.strict) {
          const speak = voiceTurnRef.current
          if (!state.completed && state.approved && d.answer_id === state.approved.answer_id) {
            state.completed = true
            const approved = state.approved
            const generation = streamGenerationRef.current
            void verifyApprovedText(state.text, approved.receipt.content_sha256).then(matches => {
              if (assuranceRef.current !== state
                || streamGenerationRef.current !== generation
                || useUIStore.getState().currentProject !== state.project
                || useChatStore.getState().sessionId !== state.sessionId) return
              if (!matches) {
                setError({ error_kind: 'assurance_publication_failed',
                  message: 'The checked answer could not be verified. Reload to recover the saved answer.' })
                return
              }
              appendMessage({ role: 'assistant', content: state.text,
                answer_id: approved.answer_id, answer_turn_id: approved.turn_id,
                origin_project: state.project, receipt: approved.receipt })
              if (speak && useUIStore.getState().assistantSpeakEnabled) {
                speechOut.speak(speechOut.assistantSpeech(state.text, userTextBefore(useChatStore.getState().messages)))
              }
            })
          } else if (state.requested) {
            state.completed = true
            state.text = ''
            setError({ error_kind: 'assurance_publication_failed',
              message: 'The checked answer ended without a valid approval. No answer was shown.' })
          }
        }
        // Modal reciprocity: a turn begun with the microphone is answered
        // aloud. Decided by `voiceTurnRef`, captured at SEND — `dictatedRef`
        // is cleared by the send itself, and the mute is read live so
        // muting mid-turn takes effect on this answer rather than the next.
        if (!state.strict && voiceTurnRef.current && useUIStore.getState().assistantSpeakEnabled) {
          const all = useChatStore.getState().messages
          const at = all.map((m) => m.role).lastIndexOf('assistant')
          if (at >= 0) speechOut.speak(speechOut.assistantSpeech(all[at].content, userTextBefore(all, at)))
        }
        voiceTurnRef.current = false
        if (d.usage) {
          // M10: server reports token counts; client renders them as-is.
          accrueUsage({
            input_tokens: d.usage.input_tokens ?? 0,
            output_tokens: d.usage.output_tokens ?? 0,
            cache_read_tokens: d.usage.cache_read_tokens ?? 0,
            cache_create_tokens: d.usage.cache_create_tokens ?? 0,
            // W-3 — the server says whether these numbers are a measurement
            // or an initialisation. An older backend omits the field; treat
            // that as reported, which is the pre-W-3 rendering.
            reported: d.usage.reported ?? true,
          })
        }
        closeStream()
        break
      }
      case 'session_done': {
        assuranceRef.current = { strict: assuranceRef.current.strict, text: '', approved: null,
          project: null, completed: true }
        voiceTurnRef.current = false
        closeStream()
        break
      }
      case 'error': {
        assuranceRef.current = { strict: assuranceRef.current.strict, text: '', approved: null,
          project: null, completed: true }
        voiceTurnRef.current = false
        const d = _frame_data<{ error_kind: string; message: string }>(frame)
        showIfReplaced(d.error_kind)
        setError({ error_kind: d.error_kind, message: d.message })
        if (d.error_kind === 'active_profile_unusable' || d.error_kind === 'unknown_profile_id') {
          // Nothing was sent or stored, so the message goes back to the box
          // instead of staying in the chat as if somebody had received it.
          const { messages: shown, setMessages, attachedFileIds, setAttachedFileIds } = useChatStore.getState()
          const unsent = shown[shown.length - 1]
          if (unsent?.role === 'user' && unsent.display === undefined) {
            setMessages(shown.slice(0, -1))
            setInput((prev) => prev.trim() ? `${unsent.content}\n\n${prev}` : unsent.content)
            // With its files, also when they are unchecked after a send.
            setAttachedFileIds([...new Set([...(unsent.attachment_file_ids ?? []), ...attachedFileIds])])
          }
        }
        closeStream()
        break
      }
    }
  }, [qc, setSessionId, appendMessage, appendTokenDelta, appendThinkingDelta, setPending,
      appendToolProgress, accrueUsage, setStreaming, setError, closeStream,
      stopProgressObserver])

  // Phase D polish #3 — auto-uncheck-after-send opt-in setting.
  // Stored in localStorage; OFF by default (matches sticky-chip intent).
  // Toggled via the ⚙ gear popover in the header.
  const [autoUncheckAfterSend, setAutoUncheckAfterSend] = useState<boolean>(
    () => readPref('chat:autoUncheckAfterSend') === '1',
  )
  useEffect(() => {
    writePref('chat:autoUncheckAfterSend', autoUncheckAfterSend ? '1' : '0')
  }, [autoUncheckAfterSend])
  const [gearOpen, setGearOpen] = useState(false)
  const gearWrapRef = useRef<HTMLDivElement>(null)
  // Walkthrough C-02: the popover closes on Escape (focus back on the gear)
  // and on a pointerdown outside it, instead of lingering over other menus.
  useEffect(() => {
    if (!gearOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      setGearOpen(false)
      gearWrapRef.current?.querySelector<HTMLElement>('[data-testid="chat-gear"]')?.focus()
    }
    const onDown = (e: PointerEvent) => {
      if (!gearWrapRef.current?.contains(e.target as Node)) setGearOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onDown)
    }
  }, [gearOpen])

  // Phase D polish #3 — pending-send modal. When the user is about to
  // send a message with ≥1 attachment AND they've never confirmed before
  // (localStorage[chat:firstSendAck] !== '1'), surface a confirm modal
  // so the default-ON behaviour doesn't ambush them.
  const [pendingSendText, setPendingSendText] = useState<string | null>(null)
  const [pendingSendAttachIds, setPendingSendAttachIds] = useState<string[]>([])

  // The last send, when the server refused it for lack of a free place.
  const refusedSendRef = useRef<{ text: string; attachIds: string[]; opts?: SendOptions; messageId?: string } | null>(null)
  const continuationRefusedRef = useRef<(item: PlanContinuation) => void>(() => {})

  // `fromCard` (guided-mode spec §6.1): a request a hub-design card queued.
  // It is the same send, except that the composer is not the source — the
  // user's draft (and its dictation flag) stays as it is, and the turn is a
  // typed one.
  const dispatchSend = useCallback((text: string, attachIds: string[], opts?: SendOptions) => {
    if (opts?.gapFollowup && (useUIStore.getState().currentProject !== opts.gapFollowup.projectName
      || useChatStore.getState().newChatSeq !== opts.gapFollowup.chatSequence
      || useChatStore.getState().sourceGapDraft !== opts.gapFollowup
      || useChatStore.getState().streaming || useChatStore.getState().pending != null
      || useChatStore.getState().requestQueue.length > 0)) return
    const requestedChecks = !opts?.continuation && !opts?.harness
      && ((opts?.resend ? opts.resend.checked : opts?.requiresChecked === true || optedIntoChecks) || requiredChecks)
    if (requestedChecks && !checksAvailable) {
      setError({ error_kind: 'assurance_unavailable',
        message: 'Answer checks are unavailable. Retry availability, or explicitly turn off checking for a new message.' })
      if (opts?.fromCard && !opts.gapFollowup) useChatStore.setState({ requestQueue: [], activeRequest: null })
      else if (!opts?.gapFollowup) setInput(text)
      return
    }
    manualNavigation()
    streamNavigationEpoch.current = navigationEpoch()
    refusedSendRef.current = null
    const generation = ++streamGenerationRef.current
    streamProjectRef.current = useUIStore.getState().currentProject
    const chatSequence = useChatStore.getState().newChatSeq
    const isCurrentStream = () => streamGenerationRef.current === generation
      && useUIStore.getState().currentProject === streamProjectRef.current
      && useChatStore.getState().newChatSeq === chatSequence
    assuranceRef.current = { strict: assuranceRef.current.strict, text: '', approved: null,
      ...(requestedChecks ? { strict: true, requested: true } : {}),
      project: useUIStore.getState().currentProject, completed: false }
    // FIRST, before the composer reset four lines below clears `dictatedRef`.
    // Reading it later — say, next to the createChatStream call that consumes
    // `input_mode` — always yields false, and the bug is invisible: the
    // request still carries the right mode, because that expression is
    // evaluated before the reset too. Only the SPOKEN answer goes missing.
    const voice = opts?.resend ? opts.resend.voice
      : opts?.fromCard || opts?.continuation ? false : dictatedRef.current
    voiceTurnRef.current = voice
    // Nobody typed a continuation: a muted marker, never a user bubble.
    if (opts?.continuation) appendMessage({ role: 'system', content: continuationMarker(opts.continuation.status) })
    else appendMessage({
      role: 'user', content: text,
      origin_project: streamProjectRef.current,
      attachment_file_ids: attachIds.length > 0 ? attachIds : undefined,
      ...(opts?.label ? { display: opts.label } : {}),
      ...(requestedChecks ? { requiresChecked: true } : {}),
    })
    // A typed turn is nobody's card request: a denial in it drops nothing.
    if ((!opts?.fromCard || opts.gapFollowup) && !opts?.continuation) useChatStore.getState().setActiveRequest(null)
    if (!opts?.fromCard && !opts?.continuation && !opts?.resend) {
      setInput('')
      dictatedRef.current = false
    }
    setStreaming(true)
    setError(null)
    const admission = (
      typeof opts?.utterance_id === 'string'
      && opts.utterance_id.length > 0
      && typeof opts?.generation === 'number'
    )
      ? { utterance_id: opts.utterance_id, generation: opts.generation }
      : {}
    const cleanup = createChatStream(
      {
        session_id: sessionId ?? undefined,
        ...(opts?.continuation ? { continuation_job_id: opts.continuation.job_id }
          : opts?.harness ? opts.harness : { message: text }),
        ...(requestedChecks ? { assurance: { version: 1, mode: 'strict' } as const } : {}),
        ...(opts?.gapFollowup ? { checked_scope: opts.gapFollowup.checked_scope,
          source_gap_ref: opts.gapFollowup.source_gap_ref } : {}),
        // Task 13 — `profile_id` is included ONLY when the user actually
        // picked one. `profileId === null` means "the server's active
        // profile", and OMITTING the field (never sending `model` either) is
        // how that stays true turn after turn — sending a selector every
        // time would re-assert a stale choice over an admin's
        // `set_active_profile` or an A8 rate-limit fallback.
        ...(profileId !== null ? { profile_id: profileId } : {}),
        attachment_file_ids: attachIds.length > 0 ? attachIds : undefined,
        // Built HERE, at send, not captured at mount or on a store
        // subscription: the user opens Results, selects a generator, and only
        // then asks. A context frozen earlier describes the screen they had
        // before they went looking, which is worse than no context at all —
        // it is a confident wrong referent.
        ui_context: buildUiContext() ?? undefined,
        // `voiceTurnRef`, not `dictatedRef`: this literal is evaluated
        // after dispatchSend has already reset the composer, so reading
        // the composer flag here always yields 'text'.
        input_mode: voiceTurnRef.current ? 'voice' : 'text',
        ...admission,
        binding_generation: generation,
        // LC-03: this client ACKs source-bound navigation in every turn.
        ui_ack: true,
      },
      (frame) => {
        if (!isCurrentStream()) return
        if (requestedChecks && !assuranceRef.current.turnId
          && !['session_init', 'error', 'session_done', 'turn_done'].includes(frame.event)) return
        // Ordinary chat can deliberately change projects within a turn. Track
        // that server-issued rebind while rejecting callbacks after user changes.
        if (frame.event === 'project_rebound' && !assuranceRef.current.strict) {
          streamProjectRef.current = typeof frame.data.to === 'string' ? frame.data.to : null
        }
        if (frame.event === 'error' && frame.data.error_kind === 'chat_server_busy') {
          // Refused before it started: the server knows nothing of this turn.
          const messageId = opts?.continuation ? undefined
            : useChatStore.getState().messages.filter((m) => m.role === 'user').at(-1)?.id
          refusedSendRef.current = { text, attachIds, messageId,
            opts: { ...opts, resend: { checked: requestedChecks, voice } } }
          if (messageId) {
            useChatStore.setState((st) => ({
              messages: st.messages.map((m) => (m.id === messageId ? { ...m, neverSent: true } : m)) }))
          }
          // Nothing a card queued behind it may run ahead of it.
          const waiting = useChatStore.getState().requestQueue.length
          useChatStore.setState({ requestQueue: [] })
          if (opts?.continuation) {
            useChatStore.setState((st) => ({ messages: st.messages.slice(0, -1) }))
            continuationRefusedRef.current(opts.continuation)
          }
          handleFrame(frame)
          setError({ error_kind: 'chat_server_busy',
            ...(opts?.continuation ? { title: 'The plan did not continue' } : {}),
            message: [frame.data.message, waiting === 1 ? 'The request waiting behind it was not sent either.'
              : waiting > 1 ? 'The requests waiting behind it were not sent either.' : ''].filter(Boolean).join(' ') })
          return
        }
        handleFrame(frame)
      },
      (err) => {
        if (!isCurrentStream()) return
        streamGenerationRef.current += 1
        assuranceRef.current = { strict: assuranceRef.current.strict, text: '', approved: null,
          project: null, completed: true }
        voiceTurnRef.current = false
        // A session that belongs to someone else is recoverable, and retrying
        // the same id never will be: the server refuses it every time. Drop it
        // and start a fresh conversation so the next send mints one owned by
        // this user. Reachable without anyone doing anything wrong — the id
        // comes from the project's shared transcript, so a co-member's GET
        // /history can mint it under their name first.
        const kind = (err as Error & { kind?: string })?.kind
        if (requestedChecks) {
          setError({ error_kind: kind ?? 'assurance_unavailable',
            message: (err as Error).message || 'The checked answer request failed.' })
          void qc.invalidateQueries({ queryKey: CHECKED_ANSWERS_QUERY_KEY })
        }
        if (kind === 'session_not_yours') {
          startNewChat()
          toast.error(
            'chat: that conversation belongs to another user — started a new one',
          )
          setStreaming(false)
          return
        }
        toast.error(`chat: connection lost — ${(err as Error).message ?? err}`)
        setStreaming(false)
      },
    )
    setStreamCleanup(cleanup)
    if (opts?.gapFollowup) useChatStore.getState().setSourceGapDraft(null)
    if (autoUncheckAfterSend && attachIds.length > 0) {
      setAttachedFileIds([])
    }
  }, [appendMessage, sessionId, profileId, handleFrame, setStreaming, setError,
      setStreamCleanup, autoUncheckAfterSend, setAttachedFileIds, startNewChat,
      optedIntoChecks, requiredChecks, checksAvailable, qc])

  const onSend = useCallback(() => {
    const text = input.trim()
    if (!text || streaming || notReady || mismatchLine) return
    const attachIds = useChatStore.getState().attachedFileIds.slice()
    // First-send confirmation modal (default-ON friction killer).
    const firstAck = readPref('chat:firstSendAck') === '1'
    if (attachIds.length > 0 && !firstAck) {
      setPendingSendText(text)
      setPendingSendAttachIds(attachIds)
      return
    }
    refocusAfterTurn.current = document.activeElement === textareaRef.current
    dispatchSend(text, attachIds)
  }, [input, streaming, notReady, mismatchLine, dispatchSend])
  // A5.5: the composer is disabled while its turn streams, which drops its focus
  // to the page. When the turn ends, focus goes back to it unless something else
  // took it meanwhile (a navigation never does).
  const refocusAfterTurn = useRef(false)
  useEffect(() => {
    if (streaming || !refocusAfterTurn.current) return
    refocusAfterTurn.current = false
    const a = document.activeElement
    if (!a || a === document.body) textareaRef.current?.focus()
  }, [streaming])

  const confirmSendWithAttachments = useCallback(() => {
    if (pendingSendText == null) return
    writePref('chat:firstSendAck', '1')
    dispatchSend(pendingSendText, pendingSendAttachIds)
    setPendingSendText(null)
    setPendingSendAttachIds([])
  }, [pendingSendText, pendingSendAttachIds, dispatchSend])

  const confirmSendWithoutFiles = useCallback(() => {
    if (pendingSendText == null) return
    writePref('chat:firstSendAck', '1')
    setAttachedFileIds([])
    dispatchSend(pendingSendText, [])
    setPendingSendText(null)
    setPendingSendAttachIds([])
  }, [pendingSendText, dispatchSend, setAttachedFileIds])

  const cancelPendingSend = useCallback(() => {
    setPendingSendText(null)
    setPendingSendAttachIds([])
  }, [])

  // Guided-mode spec §6.1 — requests the hub-design cards SEND ("Let the
  // assistant do this", the user's own click). One at a time, through the
  // typed-message path, only when no turn is streaming, no confirmation card
  // waits for an answer and the first-send modal is not open. Taking from the
  // queue is what makes each request dispatch once, however often this
  // re-renders. `attachIds = []`: card requests never carry the user's
  // attached files (the button titles say so), so the attachment modal is
  // never involved and `attachedFileIds` is left alone. Nothing here answers
  // a confirmation card — writes still wait for the user.
  const requestCount = useChatStore((s) => s.requestQueue.length)
  const pendingCard = useChatStore((s) => s.pending)
  const choice = useChatStore((s) => s.choice)
  // Reveal/return belongs to this exact card, never a replacement or project.
  const [choiceInputFor, setChoiceInputFor] = useState<typeof choice>(null)
  const choiceInputOpen = choice != null && choiceInputFor === choice
  // LC-12: a plan's job ended → the conversation continues once, held while
  // the user is typing, a turn streams, or a card waits for an answer.
  const waitingJobs = useMemo(() => {
    const latest = new Map<string, { status: string; job?: string }>()
    for (const m of messages) {
      const task = (m.tool_result as { _task?: { task_id?: string; status?: string; next_step?: { job_id?: string } } } | undefined)?._task
      if (task?.task_id && task.status) latest.set(task.task_id, { status: task.status, job: task.next_step?.job_id })
    }
    return [...latest.values()].filter((t) => t.status === 'waiting_job' && t.job).map((t) => t.job as string)
  }, [messages])
  const sendContinuation = useCallback((item: PlanContinuation) => {
    dispatchSend('', [], { continuation: item })
  }, [dispatchSend])
  const planContinuation = usePlanContinuation({
    sessionId: sessionId ?? null,
    watching: waitingJobs.length > 0,
    hold: streaming || input.trim() !== '' || pendingCard != null || choice != null || pendingSendText != null
      || notReady || Boolean(mismatchLine),
    onContinue: sendContinuation,
  })
  continuationRefusedRef.current = planContinuation.refused
  const continuationLine = (result: unknown, project: string | null | undefined): ContinuationLine | undefined => {
    const job = (result as { _task?: { status?: string; next_step?: { job_id?: string } } } | undefined)?._task
    if (job?.status !== 'waiting_job' || !job.next_step?.job_id) return undefined
    const jobId = job.next_step.job_id
    const handled = planContinuation.handled.get(jobId)
    if (handled) return { state: handled }
    if (planContinuation.due?.job_id === jobId) return { state: 'held', onContinueNow: planContinuation.continueNow }
    if (project != null && project !== currentProject) return { state: 'elsewhere', project }
    return { state: 'waiting', onStop: () => planContinuation.stopWaiting(jobId) }
  }
  const revealChoiceInput = () => {
    if (!choice || choice.allow_free_text === false) return
    setChoiceInputFor(choice)
    useUIStore.getState().setAssistantDockOpen(true)
    requestAnimationFrame(() => textareaRef.current?.focus())
  }
  //
  // Without a key for the active profile (`notReady`, the same gate as Send)
  // nothing is posted: the queue is dropped — it must not fire by surprise
  // once a key is added — and the key form below says what to do.
  useEffect(() => {
    if (requestCount === 0) return
    // A2: a card request made while the tab is mismatched is dropped, like
    // the no-key case below — it must not fire into whichever project a later
    // Reload / Switch lands on.
    if (mismatchLine) {
      useChatStore.setState({ requestQueue: [] })
      toast(`${mismatchLine} Nothing was sent to the assistant.`)
      return
    }
    if (notReady) {
      useChatStore.setState({ requestQueue: [] })
      toast('Add an API key for the assistant first — nothing was sent.')
      return
    }
    if (streaming || pendingCard != null || pendingSendText != null) return
    const req = useChatStore.getState().takeNextRequest()
    if (!req) return
    const liveAdmission = req.source === 'live'
      ? {
          utterance_id: req.id,
          generation: useChatStore.getState().utteranceGeneration,
        }
      : {}
    dispatchSend(req.text, [], { fromCard: true, label: req.label, ...liveAdmission,
      ...(req.requiresChecked ? { requiresChecked: true } : {}), ...(req.harness ? { harness: req.harness } : {}) })
  }, [requestCount, streaming, pendingCard, pendingSendText, notReady, mismatchLine, dispatchSend])

  // Live companion turns use this same send. The dock only dispatches the
  // event when a model key is present; without one it navigates locally and
  // must not start a stream that would stick on "API key missing".
  useEffect(() => {
    const onUtterance = (ev: Event) => {
      const text = (ev as CustomEvent<string>).detail
      if (typeof text !== 'string' || !text.trim()) return
      if (notReady || streaming) return
      if (useChatStore.getState().pending) return
      if (useUIStore.getState().projectMismatch) return
      const utterance_id = globalThis.crypto?.randomUUID?.()
        ?? `live-${Date.now()}-${Math.random().toString(16).slice(2)}`
      dispatchSend(text.trim(), [], {
        fromCard: true,
        utterance_id,
        generation: useChatStore.getState().utteranceGeneration,
      })
    }
    window.addEventListener('companion:live-utterance', onUtterance)
    return () => window.removeEventListener('companion:live-utterance', onUtterance)
  }, [notReady, streaming, dispatchSend])

  const onAbort = useCallback(async () => {
    streamGenerationRef.current += 1
    assuranceRef.current = { strict: assuranceRef.current.strict, text: '', approved: null,
      project: null, completed: true }
    // Stopping a turn has to stop the VOICE as well. A synthesiser that keeps
    // reading an answer the user just cancelled is the single most alarming
    // way this feature can fail — there is no visible progress bar to explain
    // why the machine is still talking.
    speechOut.cancelSpeech()
    voiceTurnRef.current = false
    // P25 re-gate note 1: Stop ends the card run too — nothing a card
    // queued is sent after the user stopped.
    useChatStore.setState({ requestQueue: [] })
    // LC-47 (UX C4): Stop with a change-set card open withdraws it; no row was applied.
    const openCard = useChatStore.getState().pending
    if (openCard && (openCard.change_set !== undefined || openCard.tool_name === 'change_set')) {
      setPending(null)
      appendMessage(settledChangeSet('aborted', openCard.confirmation_token))
    }
    if (!sessionId) return
    try {
      await postChatAbort(sessionId)
    } catch { /* idempotent */ }
    setStreaming(false)
  }, [sessionId, setStreaming, setPending, appendMessage])

  // SSE cleanup on unmount (CLAUDE.md rule) — but NOT while a turn is running.
  //
  // This panel is now mounted for the app's lifetime inside `AssistantDock`,
  // which renders it unconditionally and hides it with CSS when collapsed. So
  // the case that motivated this guard is gone: the panel answering a
  // `ui_event` by calling `setSlidePanel('results')` no longer unmounts
  // itself, because it does not live in the SlidePanel slot anymore, and
  // collapsing the dock does not unmount it either.
  //
  // The guard stays because unmount paths that still exist are exactly the
  // ones a mid-turn stream can hit: the dock's ErrorBoundary swapping in its
  // fallback after a render crash, a project switch or route change that tears
  // down the workbench tree, and HMR in dev. On any of those, closing a live
  // connection would leave the backend generating into a socket nobody is
  // reading — the reported "still streaming, no tokens on screen".
  //
  // Leaving it open is safe because `handleFrame` writes only to Zustand and
  // the query cache — never to this component's state — so the rest of the
  // turn lands correctly with the panel unmounted and renders when it comes
  // back. The connection is closed by `closeStream()` on the terminal frame,
  // by `onAbort`, and by `resetForProjectSwitch` — all of which outlive the
  // panel. An idle stream is still closed here.
  useEffect(() => {
    return () => {
      stopProgressObserver()
      const { streaming, streamCleanup } = useChatStore.getState()
      if (streaming) return
      try { streamCleanup?.() } catch { /* idempotent */ }
    }
  }, [stopProgressObserver])

  // ── per-message actions ───────────────────────────────────────────────
  //
  // Retry and edit share one move: withdraw a turn from BOTH histories, then
  // do something with the question. `postChatRewind` is the server half and
  // is awaited first — re-sending before it lands would race the rewind
  // against the turn it is clearing space for, and the model would answer with
  // the discarded exchange still in context.
  const withdrawTurn = useCallback(async (userIdx: number) => {
    const project = useUIStore.getState().currentProject
    const sequence = useChatStore.getState().newChatSeq
    const generation = streamGenerationRef.current
    const sid = useChatStore.getState().sessionId
    // A refused message never reached the server: rewinding would drop the turn
    // before it.
    const neverSent = useChatStore.getState().messages[userIdx]?.neverSent
    if (sid && !neverSent) {
      try {
        await postChatRewind(sid, 1)
      } catch {
        // A failed rewind means the model would still see the old exchange.
        // Say so rather than proceeding into a retry that quietly repeats
        // itself — the silent version is what makes retry look broken.
        toast.error('Could not rewind the conversation — try again in a moment.')
        return false
      }
    }
    if (useUIStore.getState().currentProject !== project || useChatStore.getState().newChatSeq !== sequence
      || streamGenerationRef.current !== generation) return false
    useChatStore.setState((st) => ({
      // The server has no refused message, so taking one out leaves the rest,
      // and taking out a sent one leaves the refused ones after it.
      messages: st.messages.filter((m, i) => (neverSent ? i !== userIdx : i < userIdx || m.neverSent)),
      toolProgress: {},
      error: null,
    }))
    return true
  }, [])

  // A refused message exists only here, so a reload would lose it: let the
  // browser ask first, until the user closed its banner or moved on.
  const holdsUnsent = chatError != null && messages.at(-1)?.neverSent === true
  useEffect(() => {
    if (!holdsUnsent) return
    const ask = (e: BeforeUnloadEvent) => { e.preventDefault() }
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [holdsUnsent])

  const onCopyMessage = useCallback((m: ChatMessage) => {
    // The raw markdown, not the rendered text: a copied answer is usually
    // pasted somewhere that renders markdown (a PR, a doc, an issue), where
    // the rendered form arrives as flattened prose with the table gone.
    navigator.clipboard?.writeText(m.content)
      .then(() => toast.success('Copied'))
      .catch(() => toast.error('Could not copy'))
  }, [])

  /** The user turn an assistant message is answering. */
  const precedingUserIndex = useCallback((id: string) => {
    const msgs = useChatStore.getState().messages
    const at = msgs.findIndex((x) => x.id === id)
    if (at < 0) return -1
    for (let i = at; i >= 0; i--) if (msgs[i].role === 'user') return i
    return -1
  }, [])

  const onRetryMessage = useCallback(async (m: ChatMessage) => {
    const idx = precedingUserIndex(m.id)
    if (idx < 0) return
    const question = useChatStore.getState().messages[idx]
    const attachIds = question.attachment_file_ids ?? []
    // Withdraw the ANSWER, keeping the question: it is being re-asked, not
    // retracted. dispatchSend re-appends it, so cut at the question's index.
    if (!await withdrawTurn(idx)) return
    dispatchSend(question.content, attachIds, { requiresChecked: question.requiresChecked || !!m.receipt })
  }, [precedingUserIndex, withdrawTurn, dispatchSend])

  const onEditMessage = useCallback(async (m: ChatMessage) => {
    const idx = useChatStore.getState().messages.findIndex((x) => x.id === m.id)
    if (idx < 0) return
    const text = m.content
    // The files come back with the text. Retry always carried them; Edit did
    // not, so rewording a question about an attached PDF silently re-sent it
    // with no PDF — and the chips were gone from the composer too, so there
    // was nothing on screen to notice. Always assigned, never merged: a
    // leftover from a previous compose must not ride along with a question
    // that never mentioned it.
    const files = m.attachment_file_ids ?? []
    // The whole turn goes, question included — the user is replacing it, and
    // leaving the old phrasing above the new one would show them asking twice.
    if (!await withdrawTurn(idx)) return
    setInput(text)
    if (m.requiresChecked) setCheckedSelection({ project: useUIStore.getState().currentProject,
      chat: useChatStore.getState().newChatSeq, on: true })
    useChatStore.getState().setAttachedFileIds(files)
    requestAnimationFrame(() => textareaRef.current?.focus())
  }, [withdrawTurn])

  const { continueRefused } = planContinuation
  /**
   * Re-ask the last question after a turn FAILED.
   *
   * Retry hangs off an assistant message, and a turn that dies before its
   * first token leaves none — so the case retry exists for was the one case
   * it did not cover. The rewind is not optional: `run_turn` appends the user
   * message to the server history before it calls the model, so an error does
   * not unwind it, and re-asking without rewinding stacks the question twice.
   */
  const onRetryLastTurn = useCallback(async () => {
    const refused = refusedSendRef.current
    if (refused?.opts?.continuation) {
      if (!continueRefused(refused.opts.continuation)) toast('This plan step is no longer waiting, so nothing was sent.')
      return
    }
    const msgs = useChatStore.getState().messages
    let idx = -1
    for (let i = msgs.length - 1; i >= 0; i--) {
      if (msgs[i].role === 'user') { idx = i; break }
    }
    if (idx < 0) return
    const question = msgs[idx]
    if ((refused?.opts?.resend?.checked || requiredChecks) && !checksAvailable) {
      // Said before the message is taken out of the transcript, so it is not lost.
      setError({ error_kind: 'assurance_unavailable',
        message: requiredChecks ? 'Your message was not sent again. Try again when checked answers are available.'
          : 'Your message was not sent again. To send it without checks, select Edit under it and turn off Check answers.' })
      return
    }
    if (!await withdrawTurn(idx)) return
    if (refused && refused.messageId === question.id) {
      // Exactly what was refused, a card's or a voice turn's options included.
      if (refused.opts?.gapFollowup) useChatStore.getState().setSourceGapDraft(refused.opts.gapFollowup)
      dispatchSend(refused.text, refused.attachIds, refused.opts)
      return
    }
    dispatchSend(question.content, question.attachment_file_ids ?? [], { requiresChecked: question.requiresChecked })
  }, [withdrawTurn, dispatchSend, continueRefused, checksAvailable, requiredChecks, setError])

  // ⌘/Ctrl-J toggles the assistant, and the OPEN path lands the caret in the
  // composer.
  //
  // Bound here rather than in App.tsx's global handler because this component
  // owns `textareaRef` — and a shortcut that opens the panel but leaves the
  // caret elsewhere has saved nothing, which is the failure the focus effect
  // below exists to prevent.
  //
  // Deliberately NOT guarded on an editable target, unlike the palette's
  // ⌘K/⌘P: the composer IS an editable target, and "close the assistant I am
  // typing in" is the most natural moment to press this. The modifier check
  // still comes first, so a literal "j" never toggles a panel.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey)) return
      if (e.key !== 'j' && e.key !== 'J') return
      e.preventDefault()
      const ui = useUIStore.getState()
      ui.setAssistantDockOpen(!ui.assistantDockOpen)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // Focus follows the OPENING, never the mount. The dock defaults to open, so
  // focusing on mount would steal the caret on every page load — out of the
  // project search, out of a half-filled form, out of the canvas. The ref
  // starts at the CURRENT value so the first run after mount is a no-op.
  const prevDockOpenRef = useRef(assistantDockOpen)
  useEffect(() => {
    const opened = assistantDockOpen && !prevDockOpenRef.current
    prevDockOpenRef.current = assistantDockOpen
    if (!opened) return
    if (useUIStore.getState().assistantEntry === 'profiles') return
    requestAnimationFrame(() => textareaRef.current?.focus())
  }, [assistantDockOpen])

  const onClearHistory = useCallback(() => {
    // Clear UI state in-place (does NOT trigger the project-switch reset
    // path, and does NOT null sessionId or call startNewChat — the server
    // session and its profile binding are unaffected). To wipe the on-disk
    // chat.jsonl too, the user invokes the clear_chat_history tool through
    // the agent.
    if (!confirm('Clear the conversation view? (On-disk chat.jsonl is untouched — ask the agent to clear_chat_history to wipe disk.)')) return
    useChatStore.setState({
      messages: [], pending: null, toolProgress: {}, error: null,
    })
  }, [])

  // Fix round 1 (product gap) — `startNewChat()` was reachable ONLY from the
  // cross-wire profile-switch confirm. A deployment where every configured
  // profile shares one wire had NO path at all to a fresh session short of
  // switching projects. This is the deliberate affordance for it — same
  // action the cross-wire confirm's "Switch" button takes, just without a
  // profile change attached.
  const onNewChat = useCallback(() => {
    startNewChat()
  }, [startNewChat])

  // ── Task 13 — profile dropdown + cross-wire switch confirm ───────────────
  //
  // `getChatProfiles()` is member-level (every authenticated user may read
  // which profiles exist), so the query itself needs no gating — but per
  // ADR-0001 (unresolvable data ships as a distinct state, never silently
  // reinterpreted as "empty") a REFUSED fetch must render differently from a
  // resolved-but-empty list. Three states before "ready", all disabled:
  // loading (`!profilesQuery.data`), refused (`profilesQuery.isError`), and
  // empty (`data.profiles.length === 0`).
  const profilesQuery = useChatProfiles()
  const modelSelectRef = useRef<HTMLSelectElement>(null)

  useEffect(() => {
    if (!assistantDockOpen) {
      if (assistantEntry != null) useUIStore.getState().setAssistantEntry(null)
      return
    }
    if (assistantEntry == null) return
    if (assistantEntry === 'speak') {
      setDictationPanelRequested(true)
      useUIStore.getState().setAssistantEntry(null)
      return
    }
    if (assistantEntry === 'compose') {
      if (choice) setChoiceInputFor(choice)
      useUIStore.getState().setAssistantEntry(null)
      return
    }
    if (assistantEntry !== 'profiles') return
    if (streaming) return
    if (profilesQuery.isError) {
      useUIStore.getState().setAssistantEntry(null)
      return
    }
    if (profilesQuery.data == null) return
    if (profilesQuery.data.profiles.length === 0) {
      useUIStore.getState().setAssistantEntry(null)
      return
    }
    const select = modelSelectRef.current
    if (select == null || select.disabled) return
    select.focus()
    useUIStore.getState().setAssistantEntry(null)
  }, [assistantDockOpen, assistantEntry, profilesQuery.data, profilesQuery.isError, streaming, choice])

  const chatProfiles = profilesQuery.data?.profiles ?? []
  const activeProfileId = profilesQuery.data?.active_profile_id ?? null
  // `profileId` (the store's explicit pick) wins; `null` falls back to
  // whatever the server currently has active. Both are real profile ids from
  // the SAME fetch, so this never lands on an id absent from `chatProfiles`
  // except in the brief window before the fetch resolves — handled by the
  // disabled placeholder below rather than by this fallback.
  // P28 A3: a null pick shows the session's bound profile when it has one —
  // the one its next turn runs on — so the dropdown, the Send gate and the
  // cross-wire check below agree.
  const boundProfileId = useChatStore((s) => s.boundProfileId)
  const selectedProfileId = profileId ?? boundProfileId ?? activeProfileId
  const selectedProfileMeta = chatProfiles.find((p) => p.id === selectedProfileId) ?? null

  const [pendingProfilePick, setPendingProfilePick] = useState<{ id: string; label: string } | null>(null)

  const onPickProfile = useCallback((id: string) => {
    const target = chatProfiles.find((p) => p.id === id)
    if (!target) return
    // Cross-wire (anthropic ⇄ openai) profiles do not share a session the
    // way two profiles on the same wire can — the confirm exists because
    // picking one silently mid-conversation would otherwise look like the
    // same assistant continuing when the backend has actually started over.
    //
    // Fix round 1 — FAIL SAFE when the current selection's wire is UNKNOWN
    // (`selectedProfileMeta === null`, e.g. an admin deleted the profile
    // `profileId` still points at). The old guard required a known
    // same-wire baseline to trigger the confirm, so an unknown baseline
    // short-circuited straight to `setProfileId` — a silent wire change
    // wearing the same-wire path. Treat "cannot prove it's same-wire" as
    // cross-wire: one extra confirm click costs less than a session
    // continuing under a provider it never agreed to switch to.
    //
    // No profile at all, and no answer in the chat: nothing to continue.
    const nothingAnswered = selectedProfileId === null
      && !useChatStore.getState().messages.some((m) => m.role === 'assistant' || m.role === 'tool')
    if (!nothingAnswered && (!selectedProfileMeta || selectedProfileMeta.wire !== target.wire)) {
      setPendingProfilePick({ id: target.id, label: target.label })
      return
    }
    setProfileId(id)
    // The notice asked for this choice.
    if (useChatStore.getState().error?.error_kind === 'active_profile_unusable') setError(null)
  }, [chatProfiles, selectedProfileId, selectedProfileMeta, setProfileId, setError])

  const confirmProfileSwitch = useCallback(() => {
    if (!pendingProfilePick) return
    setProfileId(pendingProfilePick.id)
    startNewChat()
    setPendingProfilePick(null)
  }, [pendingProfilePick, setProfileId, startNewChat])

  const cancelProfileSwitch = useCallback(() => setPendingProfilePick(null), [])

  // The Progress block and the monitor line go under the LAST row of their tool
  // (the result row): in Expert the request row (→ tool) shares the tool_use_id
  // and must not repeat them (issue 19).
  const toolProgressUi = useRef<ToolProgressUi>({ open: new Set(), focused: null }).current
  const lastToolRowIndex = new Map<string, number>()
  messages.forEach((msg, i) => {
    if (msg.role === 'tool' && msg.tool_use_id) lastToolRowIndex.set(msg.tool_use_id, i)
  })
  const monitorRowIndex = monitorLine ? lastToolRowIndex.get(monitorLine.toolUseId) ?? -1 : -1

  return (
    <div
      className="flex flex-col h-full overflow-hidden bg-bg relative"
      data-testid="chat-panel"
      onDragEnter={onDragEnter}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <ChatAnnouncer />
      {dragActive && (
        <div
          className="absolute inset-0 z-50 bg-accent/15 border-[3px] border-dashed border-accent rounded-md flex items-center justify-center pointer-events-none"
          data-testid="chat-drop-overlay"
        >
          <div className="text-accent text-sm font-medium px-4 py-2 bg-bg-2 rounded shadow">
            Drop documents, tables, images or network files (≤ 25 MB each)
          </div>
        </div>
      )}
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept={UPLOAD_ACCEPT}
        className="hidden"
        onChange={onFileInputChange}
        data-testid="chat-file-input"
      />
      <div className="flex items-center gap-2 px-3 h-8 border-b border-border bg-bg-2 shrink-0">
        {profilesQuery.isError ? (
          // ADR-0001 — a REFUSED fetch, never rendered as "no models
          // configured": that text means the server was reachable and said
          // "zero profiles exist", a materially different fact from
          // "couldn't find out".
          <select
            ref={modelSelectRef}
            disabled
            data-profiles-state="error"
            className="max-w-[9rem] truncate bg-bg border border-border rounded px-1 py-0.5 text-[10px] text-danger"
            title="Could not load models — check your connection and try again"
            data-testid="chat-model-select"
          >
            <option>Could not load models</option>
          </select>
        ) : !profilesQuery.data ? (
          <select
            ref={modelSelectRef}
            disabled
            data-profiles-state="loading"
            className="max-w-[9rem] truncate bg-bg border border-border rounded px-1 py-0.5 text-[10px] text-muted"
            data-testid="chat-model-select"
          >
            <option>Loading models…</option>
          </select>
        ) : chatProfiles.length === 0 ? (
          <select
            ref={modelSelectRef}
            disabled
            data-profiles-state="empty"
            className="max-w-[9rem] truncate bg-bg border border-border rounded px-1 py-0.5 text-[10px] text-muted"
            title="No profiles are configured — ask an administrator to add one in Settings"
            data-testid="chat-model-select"
          >
            <option>No models configured</option>
          </select>
        ) : (
          <select
            ref={modelSelectRef}
            value={selectedProfileId ?? ''}
            onChange={(e) => onPickProfile(e.target.value)}
            disabled={streaming}
            data-profiles-state="ready"
            // The dock is 380px and a native <select> sizes its closed box to
            // its widest option — a long profile label would otherwise widen
            // the whole header row. `truncate` + `title` keep the full label
            // reachable on hover without that.
            className="max-w-[9rem] truncate bg-bg border border-border rounded px-1 py-0.5 text-[10px]"
            title={selectedProfileMeta?.label ?? 'Choose a model'}
            data-testid="chat-model-select"
          >
            {/* The chosen profile is not in the list: without this the browser
                would show the first one as if it were chosen. */}
            {selectedProfileMeta === null && (
              <option value={selectedProfileId ?? ''} disabled>Choose a model</option>
            )}
            {chatProfiles.map((p) => (
              <option key={p.id} value={p.id}>{p.label}</option>
            ))}
          </select>
        )}
        <UsageMeter />
        {/* Global mute for spoken answers. Beside the gear rather than inside
            it: the spec pairs reciprocity with "a global mute", and a mute
            you have to open a popover to reach is not one you can hit while
            the machine is mid-sentence. Hidden entirely where the platform has
            no speech synthesis — a dead toggle is worse than no toggle. */}
        {speechOut.isSpeechOutAvailable() && (
          <button
            className="px-1.5 py-0.5 text-[10px] rounded bg-bg-2 hover:bg-bg-3 border border-border"
            style={{ color: assistantSpeakEnabled ? 'var(--color-accent)' : 'var(--color-muted)' }}
            onClick={() => { if (assistantSpeakEnabled) speechOut.cancelSpeech(); toggleAssistantSpeak() }}
            title={assistantSpeakEnabled
              ? 'Spoken answers are on for dictated questions — click to mute'
              : 'Spoken answers are muted — click to unmute'}
            aria-label="Mute spoken answers"
            aria-pressed={!assistantSpeakEnabled}
            data-testid="chat-speak-toggle"
          >
            {assistantSpeakEnabled ? '🔊' : '🔇'}
          </button>
        )}
        {/* Phase D polish #3 — ⚙ gear popover for chat-panel preferences.
            Currently holds one toggle (auto-uncheck after send); future
            settings live here too. */}
        <div className="relative" ref={gearWrapRef}>
          <button
            className="px-1.5 py-0.5 text-[10px] rounded bg-bg-2 hover:bg-bg-3 border border-border text-muted"
            onClick={() => setGearOpen((v) => !v)}
            title="Chat panel settings"
            aria-label="Chat panel settings"
            aria-expanded={gearOpen}
            data-testid="chat-gear"
          >
            ⚙
          </button>
          {gearOpen && (
            <div
              className="absolute top-full right-0 mt-1 z-[100] w-64 bg-bg border border-border rounded shadow-lg p-2 text-[11px]"
              data-testid="chat-gear-popover"
            >
              <label className="flex items-start gap-2 cursor-pointer hover:bg-bg-2/40 rounded px-1 py-1">
                <input
                  type="checkbox"
                  className="mt-0.5 accent-accent"
                  checked={autoUncheckAfterSend}
                  onChange={(e) => setAutoUncheckAfterSend(e.target.checked)}
                />
                <span>
                  <span className="text-text font-medium">Auto-uncheck after send</span>
                  <span className="block text-muted text-[10px] mt-0.5">
                    Attachments stay in the project, but their checkboxes
                    clear after each send so the next message starts fresh.
                  </span>
                </span>
              </label>
            </div>
          )}
        </div>
        {unseenExportCount > 0 && (
          <button
            className="px-2 py-0.5 text-[10px] rounded bg-accent/20 hover:bg-accent/30 border border-accent/50 text-accent"
            onClick={clearUnseenExports}
            title="New files generated by the agent — click to acknowledge. Click the file's ↓ to download."
            data-testid="chat-exports-badge"
          >
            New exports ({unseenExportCount})
          </button>
        )}
        {/* Fix round 1 — the only other path to `startNewChat()` was the
            cross-wire confirm's "Switch" button, which a same-wire-only
            deployment never surfaces. `title`/`aria-label` carry the meaning
            so a compact icon button fits the 380px dock header alongside the
            dropdown, UsageMeter, gear, and exports badge without widening
            the row. */}
        <button
          className="ml-auto px-1.5 py-0.5 text-[10px] rounded bg-bg-2 hover:bg-bg-3 border border-border"
          onClick={onNewChat}
          disabled={streaming}
          data-testid="chat-new-chat"
          title="Start a new chat (new session; the on-screen conversation and current profile binding reset)"
          aria-label="Start a new chat"
        >
          🆕
        </button>
        <button
          className="px-2 py-0.5 text-[10px] rounded bg-bg-2 hover:bg-bg-3 border border-border"
          onClick={onClearHistory}
          disabled={streaming || messages.length === 0}
          data-testid="chat-clear-history"
          title="Clear the on-screen conversation. The on-disk chat.jsonl is untouched."
        >
          Clear
        </button>
        {streaming && (
          <button
            className="px-2 py-0.5 text-[10px] rounded bg-rose-500/20 hover:bg-rose-500/30 border border-rose-500/50"
            onClick={onAbort}
            data-testid="chat-abort"
          >
            Stop
          </button>
        )}
      </div>
      {/* Task 13 — cross-wire profile switch confirm. Inline rather than a
          modal: it interrupts nothing (the dropdown pick already committed
          nothing) and the whole decision fits in one sentence. */}
      {pendingProfilePick && (
        <div
          className="flex items-center gap-2 px-3 py-1 text-[11px] bg-accent/10 border-b border-accent/30 text-text shrink-0"
          data-testid="chat-profile-switch-confirm"
        >
          <span>Switching to {pendingProfilePick.label} starts a new chat</span>
          <button
            className="px-2 py-0.5 rounded bg-accent text-bg hover:opacity-90"
            onClick={confirmProfileSwitch}
            data-testid="chat-profile-switch-confirm-btn"
          >
            Switch
          </button>
          <button
            className="px-2 py-0.5 rounded bg-bg border border-border hover:bg-bg-3"
            onClick={cancelProfileSwitch}
            data-testid="chat-profile-switch-cancel-btn"
          >
            Cancel
          </button>
        </div>
      )}
      <ErrorBanner
        onRetry={onRetryLastTurn}
        activeProfileLabel={selectedProfileMeta?.label ?? null}
        sessionProfile={
          selectedProfileMeta
            ? { id: selectedProfileMeta.id, label: selectedProfileMeta.label }
            : null
        }
      />
      {historyGap > 0 && (
        <div
          role="status"
          className="border-l-2 border-amber-500 bg-warn/5 px-3 py-2 mx-3 my-2 text-xs"
          data-testid="chat-history-gap"
        >
          <div className="font-medium text-amber-400 mb-0.5">
            {historyGap} earlier {historyGap === 1 ? 'message' : 'messages'} could not be read
          </div>
          <div className="text-muted">
            Part of this project&apos;s saved conversation is damaged and has been
            skipped. What you see below is incomplete.
          </div>
        </div>
      )}
      {interruptedTurn && (
        <div
          role="status"
          className="border-l-2 border-amber-500 bg-warn/5 px-3 py-2 mx-3 my-2 text-xs"
          data-testid="chat-interrupted-turn"
        >
          <div className="font-medium text-amber-400 mb-0.5">
            Your last message was interrupted
          </div>
          <div className="text-muted mb-2">
            It was never answered, so it is not part of the conversation below.
          </div>
          {/* Shown verbatim: this is the thing the user lost, and reading it
              is what lets them decide whether it is still worth sending. */}
          <blockquote className="border-l border-border pl-2 text-text whitespace-pre-wrap break-words">
            {interruptedTurn.user}
          </blockquote>
          <div className="flex items-center gap-2 mt-2">
            <button
              className="px-2 py-1 text-[11px] rounded bg-bg-2 hover:bg-bg-3 border border-border"
              onClick={() => {
                setInput(interruptedTurn.user)
                setInterruptedTurn(null)
              }}
              data-testid="chat-interrupted-restore"
            >
              Put it back in the composer
            </button>
            <button
              className="px-2 py-1 text-[11px] rounded text-muted hover:text-text"
              onClick={() => setInterruptedTurn(null)}
              data-testid="chat-interrupted-dismiss"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}
      <div className="relative flex-1 min-h-0 flex flex-col">
        <div
          ref={messagesScrollRef}
          className="flex-1 min-h-0 overflow-y-auto"
          data-testid="chat-messages"
          onScroll={onMessagesScroll}
        >
        {/* The launch orientation (spec: "The launch orientation"). This was
            `ChatEmptyState`, gated on `!currentProject` — so it was invisible
            in exactly the case the spec cares most about, a project already
            open whose name, size and solve status the assistant should be
            able to state without being asked. The no-project variant is now
            one branch of it rather than the whole thing.

            Still gated on an empty conversation: a returning user replaying
            stale chat history is not being oriented, and a greeting pinned
            above a live conversation is a header repeating what they have
            moved past. */}
        {messages.length === 0 && <ChatLaunchGreeting />}
        {/* The start menu: the harness's workflows for this context. A click
            SENDS the workflow's opening request through the request queue,
            labelled with the chip (owner decision Q10) — the same path the
            hub-design cards use — so one click starts the flow. Absent until
            the menu is known; never a spinner, never an error. */}
        {/* UX M8 (U3): without a usable assistant a chip would send into
            nothing, so the menu waits for the key the greeting offers. */}
        {messages.length === 0 && effectiveReady !== false && Array.isArray(workflowMenu.data?.workflows)
          && workflowMenu.data.workflows.length > 0 && (
          <ChatStarterChips
            prompts={workflowMenu.data.workflows.map((w) => ({
              label: w.title, text: w.opening_request, title: w.intent,
            }))}
            disabled={streaming}
            onPick={(p) => {
              sendRequest(p.text, { source: 'start-menu', label: p.label })
            }}
          />
        )}
        {messages.map((m, index) => {
          // Assistant memory (UX M4): a memory card's call is one settled line.
          if (isMemoryRow(m)) {
            const settled = memorySettledAt(messages, index, { streaming, pending: pendingCard != null })
            if (!settled) return null
            return (
              <div key={m.id} className="px-3 py-1.5 text-muted text-[11px] leading-snug"
                data-role={m.role} data-testid="chat-message">
                <MemorySettledLine settled={settled} toolUseId={m.tool_use_id!} />
              </div>
            )
          }
          // Issue 04 (S1b): a job tool's mark follows its `_outcome`.
          const outcomeNow = m.role === 'tool' ? currentToolOutcome(messages, index) : null
          // P26 item 6: Guided renders a declined card as one plain line.
          const setReceipt = changeSetReceiptOf(m.change_set_receipt?.receipt)
          const notRun = m.role === 'tool' && !outcomeNow && !setReceipt ? notRunToolLine(m.content, uiMode === 'guided') : null
          const toolLine = m.role === 'tool' && uiMode === 'guided' && !setReceipt && !notRun
            ? (outcomeNow && m.tool_name ? guidedOutcomeLine(m.tool_name, outcomeNow) : guidedToolLine(m.content)) : null
          if (toolLine?.hidden) return null
          if (toolLine && m.tool_use_id && REQUEST_LINE.test(m.content)
            && guidedSettledToolIds(messages).has(m.tool_use_id)) return null
          // Issue 04 S4a: the card's own "You declined" line gives way to the
          // backend's denied line for the same call, which says the same.
          if (toolLine && m.tool_use_id && DENIED_LINE.test(m.content) && messages.some(o => o !== m && o.role === 'tool'
            && o.tool_use_id === m.tool_use_id && toolOutcomeOf(o.tool_result, o.tool_name)?.outcome === 'denied')) return null
          // LC-24: a call that never got an outcome, with a later user or
          // assistant message and no turn running, ended unanswered (Stop, a
          // dropped stream, a reload): never "Working". Both modes say so.
          const abandoned = m.role === 'tool' && !(toolLine && toolLine.hidden) && !streaming && pendingCard == null
            && messages.slice(index + 1).some(o => o.role === 'user' || o.role === 'assistant')
            && !!m.tool_use_id && REQUEST_LINE.test(m.content) && !outcomeNow
            && !guidedSettledToolIds(messages).has(m.tool_use_id)
          const toolLabel = toolLine && !toolLine.hidden
            ? (abandoned ? `No answer: ${guidedToolPhrase(REQUEST_LINE.exec(m.content)![1])} (the turn ended first)` : toolLine.label)
            : null
          // Issue 04 S4a: a call your project rule blocked links to where that rule is set.
          const accessLink = outcomeNow?.mark.outcome === 'denied'
            && toolOutcomeOf(m.tool_result, m.tool_name)?.reason === 'user_restriction' ? (
              <button type="button" className="ml-2 font-sans text-[11px] text-link underline underline-offset-2"
                onClick={openChatAccess} data-testid="chat-tool-access-link">Access and approvals ›</button>
            ) : null
          const toolMessage = toolLine && !toolLine.hidden ? toolLine.message ?? null : null
          return (
          <div
            key={m.id}
            className={
              'px-3 py-1.5 text-[13px] leading-relaxed tracking-[-0.005em] ' +
              (m.role === 'user' ? 'text-text bg-bg-2/40 border-b border-border/40' :
               m.role === 'tool' ? 'text-muted font-mono text-[11px] tracking-normal leading-snug' :
               // Task 13 — model_fallback lines. Distinct from a plain
               // assistant bubble (italic, muted, no markdown) without going
               // as far as the tool row's monospace treatment.
               m.role === 'system' ? 'text-muted italic text-[11px] tracking-normal leading-snug' :
               'text-text')
            }
            data-role={m.role}
            data-testid="chat-message"
          >
            {/* Task 13 — accumulated `thinking` SSE deltas. Minimal collapsed-
                by-default block, above the answer since thinking precedes the
                model's text in the turn. Gated on presence, not truthiness of
                content, so a turn with no thinking block renders nothing. */}
            {m.role === 'assistant' && m.thinking && (
              <details className="mb-1 text-muted text-[11px]" data-testid="chat-thinking-block">
                <summary className="cursor-pointer select-none">Thinking</summary>
                <div className="whitespace-pre-wrap pt-1">{m.thinking}</div>
              </details>
            )}
            {/* Assistant replies are GitHub-flavored markdown (tables, bold,
                headers, lists) — render them. User/tool messages are plain
                text; keep their newlines with pre-wrap so multi-line input and
                tool tags aren't flattened. */}
            {m.role === 'assistant'
              ? <ChatMarkdown lineBreaks={Boolean(m.answer_id && m.receipt)} plainNames={{ userText: userTextBefore(messages, index) }}>{m.content}</ChatMarkdown>
              : m.role === 'user' ? <UserMessageText message={m} />
              : setReceipt ? <ChangeSetReceiptCard receipt={setReceipt} labels={m.change_set_receipt?.labels}
                  reasons={m.change_set_receipt?.reasons} />
              // SC-07 S5b R6: a Site 3D open's row says only what the ACK has shown (UX (14) ask 1).
              : m.role === 'tool' && m.tool_use_id && site3dOpen[m.tool_use_id]
                ? <Site3dOpenHeader state={site3dOpen[m.tool_use_id]} guided={uiMode === 'guided'} />
              : notRun ? (
                <>
                  {/* The words carry the meaning; the mark is hidden from readers (UX 37). */}
                  <span aria-hidden="true" className="text-warn mr-1" data-testid="chat-tool-glyph" data-outcome="not_run">✗</span>
                  {/* Expert: only the tool name is monospace; the sentence reads in sans (UX 37 nit). */}
                  <span className={uiMode === 'guided' ? 'font-sans text-[12px] text-text' : 'whitespace-pre-wrap break-words [overflow-wrap:anywhere]'}
                    data-testid="chat-tool-label">{notRun.lead}<span className="font-sans text-[12px] text-text">{` — ${notRun.words}`}</span></span>
                </>
              )
              : toolLabel ? (
                <>
                  {outcomeNow && <OutcomeGlyph mark={outcomeNow.mark} />}
                  <span className="font-sans text-[12px] text-text" data-testid="chat-tool-label"
                    title={outcomeNow ? TOOL_OUTCOME_TITLES[outcomeNow.mark.outcome] : undefined}>{toolLabel}</span>
                  {accessLink}
                  {toolMessage && (
                    <span className="block font-sans text-[12px] text-text whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                      data-testid="chat-tool-message">{toolMessage}</span>
                  )}
                  <details className="mt-0.5" data-testid="chat-tool-details">
                    <summary className="cursor-pointer select-none font-sans">Details</summary>
                    <span className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{m.content}</span>
                  </details>
                </>
              )
              : outcomeNow && m.tool_name ? (
                <>
                  <span className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]" data-testid="chat-tool-outcome"
                    title={TOOL_OUTCOME_TITLES[outcomeNow.mark.outcome]}>
                    <OutcomeGlyph mark={outcomeNow.mark} />{`${m.tool_name} (${toolOutcomeWords(outcomeNow)})`}
                  </span>
                  {accessLink}
                  {/* Issue 04 S4a/S4b: a tool_error's message (a refusal, a raise or a
                      timeout), collapsed as in Guided; result lines carry no newline. */}
                  {m.content.includes('\n') && (
                    <details className="mt-0.5" data-testid="chat-tool-details">
                      <summary className="cursor-pointer select-none font-sans">Details</summary>
                      <span className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                        data-testid="chat-tool-message">{m.content.slice(m.content.indexOf('\n') + 1)}</span>
                    </details>
                  )}
                </>
              )
              : <span className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">
                {m.content}
                {abandoned && <span data-testid="chat-tool-no-answer">{' · no answer (the turn ended first)'}</span>}
              </span>}
            {m.role === 'assistant' && m.answer_id && m.receipt && <CheckedEvidenceCard answerId={m.answer_id} receipt={m.receipt} />}
            {m.role === 'assistant' && m.answer_id && m.receipt?.chart && <CheckedChart chart={m.receipt.chart} profile={m.receipt.request_scope?.profile} entity={m.receipt.request_scope?.entity_id} />}
            {m.role === 'tool' && m.tool_use_id && (
              <>
                <Site3dOpenLine state={site3dOpen[m.tool_use_id]} />
                <AssistantResultCard result={m.tool_result} disabled={streaming || notReady || Boolean(mismatchLine)}
                  disabledReason={notReady ? UNATTENDED_BLOCK_WORDS.no_provider : mismatchLine ?? undefined}
                  continuation={continuationLine(m.tool_result, m.origin_project)}
                  toolWords={uiMode === 'guided' ? guidedToolPhrase : undefined}
                  onRequest={(text, label) => useChatStore.getState().sendRequest(text, { source: 'assistant-task', ...(label ? { label } : {}) })} />
                {m.tool_name === 'get_input_workbook' && <WorkbookDownloadCard result={m.tool_result} />}
                {m.tool_name === 'live_fetch_tariff' && <LiveFetchResultSlot result={m.tool_result} />}
                <RunEstimateLine toolName={m.tool_name} result={m.tool_result} />
                {index === lastToolRowIndex.get(m.tool_use_id) && <ToolProgressDetails toolUseId={m.tool_use_id} ui={toolProgressUi} />}
                {monitorLine && index === monitorRowIndex && (
                  <DetachedMonitorLine line={monitorLine} onStop={stopMonitoring} />
                )}
              </>
            )}
            {m.role === 'assistant' && m.interrupted && (
              <div className="mt-1 text-[11px] text-amber-400" data-testid="chat-interrupted-note">
                This turn did not finish ({m.interrupted.replace(/_/g, ' ')}). It is
                shown for reference; the assistant does not see it on later turns.
              </div>
            )}
            {m.neverSent && (
              <div className="mt-1 text-[10px] text-muted" data-testid="chat-not-sent">Not sent</div>
            )}
            {m.role === 'user' && m.turnCheck === 'unchecked' && (
              <div className="mt-1 text-[10px] text-muted" data-testid="chat-turn-check-unchecked"
                title="The answer to this message is not checked against the project's results.">{ANSWER_NOT_CHECKED}</div>
            )}
            {m.role === 'user' && m.turnCheck === 'checking' && streaming && m.id === [...messages].reverse().find(x => x.role === 'user')?.id && (
              <div className="mt-1 text-[10px] text-muted" data-testid="chat-turn-check-checking"
                title="The answer to this message is checked against the project's results before it is shown.">Answer will be checked</div>
            )}
            {m.role === 'user' && m.attachment_file_ids && m.attachment_file_ids.length > 0 && (
              <ReplayAttachmentChips fileIds={m.attachment_file_ids} />
            )}
            <MessageActions message={m} streaming={streaming}
              onCopy={onCopyMessage} onRetry={onRetryMessage} onEdit={onEditMessage} />
          </div>
          )
        })}
        <ChoiceCard companion={!assistantDockOpen} target={companionChoiceTarget}
          inputOpen={assistantDockOpen && choiceInputOpen} onFreeText={revealChoiceInput} />
        {assistantDockOpen ? <ConfirmationCard /> : null}
        </div>
        {showJumpLatest && (
          <button
            type="button"
            className="absolute bottom-2 left-1/2 -translate-x-1/2 z-10 px-2.5 py-1 text-[11px] rounded border border-border bg-bg-2/95 text-text shadow-sm hover:bg-bg-3"
            onClick={scrollToLatest}
            data-testid="chat-jump-latest"
          >
            ↓ Latest
          </button>
        )}
      </div>
      {/* Phase D polish #5 — touch-device fallback hint. Shows once on first
          coarse-pointer mount; auto-dismisses after 5 s OR on click. */}
      {touchHintVisible && (
        <button
          className="text-[11px] px-3 py-2 bg-accent/15 border-t border-accent/40 text-accent text-left hover:bg-accent/25 transition-colors shrink-0"
          onClick={dismissTouchHint}
          data-testid="chat-touch-hint"
        >
          💡 Tap 📎 to pick a file or 📋 to paste an image / PDF from your
          clipboard. (Drag-drop isn't available on touch devices — tap to
          dismiss.)
        </button>
      )}
      {/* Phase D — live upload chip strip. Hidden when no project loaded or
          no uploads exist. Each chip carries a checkbox controlling
          attach-to-next-message + a delete (trash) button. */}
      <WorkflowStrip />
      <GoalStrip />
      <ExternalAgentStrip />
      <ChatAccess checked={optedIntoChecks || requiredChecks} />
      {/* Keep this under the mounted panel so the summary observes the exact
          next-turn selection used by dispatchSend, including a pilot opt-in.
          The portal changes only its DOM surface, never chat/stream identity. */}
      {companionAccessTarget && createPortal(
        <ChatAccess checked={optedIntoChecks || requiredChecks} companion />, companionAccessTarget)}
      <CheckedAnswerControl checked={optedIntoChecks || requiredChecks} required={requiredChecks}
        available={checksAvailable} loading={checkedCapabilities.isPending} failed={checkedCapabilities.isError}
        mode={checkedCapabilities.data?.mode} busy={streaming || pendingSendText != null}
        onChange={on => setCheckedSelection({ project: currentProject, chat: newChatSeq, on })}
        onRetry={() => { void checkedCapabilities.refetch() }} />
      {sourceGapDraft && sourceGapDraft.projectName === currentProject && sourceGapDraft.chatSequence === newChatSeq &&
        <SourceGapFollowupCard draft={sourceGapDraft} unavailable={!checksAvailable}
          disabled={streaming || notReady || !!mismatchLine || !checksAvailable || !!pendingCard || requestCount > 0 || pendingSendText != null}
          dismiss={() => useChatStore.getState().setSourceGapDraft(null)} send={() => {
            if (streaming || notReady || mismatchLine || !checksAvailable || pendingCard || requestCount > 0 || pendingSendText != null) return
            const draft = useChatStore.getState().sourceGapDraft
            if (draft) dispatchSend(draft.message, [], { fromCard: true, label: 'Checked source-gap follow-up',
              requiresChecked: true, gapFollowup: draft })
          }} />}
      <UploadChipStrip
        uploads={uploads}
        attachedFileIds={attachedFileIds}
        toggleAttached={toggleAttached}
        onDelete={onDeleteChip}
        currentProject={currentProject}
      />
      {/* The key form, inline, while Send is gated — unless the error
          banner above already shows it for a missing_api_key turn. */}
      {mismatchLine ? (
        <div className="px-3 py-2 border-t border-border bg-bg-2 shrink-0 text-[12px] text-muted"
             data-testid="chat-send-gate">{mismatchLine}</div>
      ) : notReady && chatError?.error_kind !== 'missing_api_key' && (
        <div className="px-3 py-2 border-t border-border bg-bg-2 shrink-0 text-[12px] text-muted"
             data-testid="chat-send-gate">
          The assistant needs an API key for the active model before it can answer.
          <ApiKeySetup />
        </div>
      )}
      {choice && choiceInputOpen && <div className="xl:hidden px-3 py-1.5 text-xs shrink-0">
        {choice.allow_free_text === false && <p>Compose a separate message. Return to the options to answer this choice.</p>}
        <button type="button" className="underline" onClick={() => {
          setChoiceInputFor(null)
          requestAnimationFrame(scrollTranscriptToEnd)
        }}>Return to choices</button>
      </div>}
      <div
        className={`flex flex-col border-t border-border bg-bg-2 shrink-0 min-h-min ${(pendingCard && streaming) || (choice && !choiceInputOpen) ? 'max-xl:hidden' : ''}`}
        // The complete toolbar sets the intrinsic desktop minimum, including
        // dictation settings. Short saved heights must not let it extend over
        // Check answers. Keep the touch floor and saved resize preference.
        // On narrow screens a waiting card needs the disabled composer's space;
        // keep it mounted so the draft and sizing return after the decision.
        style={{ height: promptHeight, minHeight: isCoarsePointer ? 200 : undefined }}
        data-testid="chat-prompt-container"
      >
        <div
          onMouseDown={onDragStart}
          className="h-2 cursor-row-resize flex items-center justify-center hover:bg-bg-3/50 transition-colors group"
          title="Drag to resize the prompt"
          data-testid="chat-prompt-resize"
        >
          <div className="w-8 h-[2px] rounded-full bg-border group-hover:bg-accent/60 transition-colors" />
        </div>
        <div className="flex items-stretch gap-2 px-2 pb-2 flex-1 min-h-0">
          <div className="flex flex-col gap-1 self-end pb-0.5">
            {/* Phase D polish #5 — 44×44 px touch targets on coarse pointers
                (WCAG 2.5.5). Desktop stays compact. */}
            <button
              className={
                (isCoarsePointer
                  ? 'min-w-[44px] min-h-[44px] text-lg '
                  : 'px-2 py-1 text-[10px] ') +
                'rounded bg-bg-3/40 hover:bg-bg-3 border border-border text-muted'
              }
              onClick={onClickFilePicker}
              disabled={streaming || !currentProject}
              title={
                currentProject
                ? 'Upload documents, tables, images or network files (≤25 MB)'
                  : 'Load a project first'
              }
              aria-label="Upload a file"
              data-testid="chat-file-picker"
            >
              📎
            </button>
            <button
              className={
                (isCoarsePointer
                  ? 'min-w-[44px] min-h-[44px] text-lg '
                  : 'px-2 py-1 text-[10px] ') +
                'rounded bg-bg-3/40 hover:bg-bg-3 border border-border text-muted'
              }
              onClick={handlePasteFromClipboard}
              disabled={streaming || !currentProject}
              title={
                currentProject
                  ? 'Paste image or PDF from clipboard'
                  : 'Load a project first'
              }
              aria-label="Paste image or PDF from clipboard"
              data-testid="chat-paste-image"
            >
              📋
            </button>
            <DictationControls
              speech={speech} language={dictationLanguage} onLanguage={setDictationLanguage}
              onInsert={onSpeechFinal} streaming={streaming} dockOpen={assistantDockOpen}
              project={currentProject} coarsePointer={isCoarsePointer}
              panelRequested={dictationPanelRequested}
              onPanelRequestConsumed={consumeDictationRequest}
            />
          </div>
          <div className="flex-1 min-w-0 min-h-0 flex flex-col">
            <textarea
              ref={textareaRef}
              className="flex-1 min-h-0 bg-bg border border-border rounded px-2 py-1.5 text-[13px] leading-relaxed tracking-[-0.005em] resize-none focus:outline-none focus:border-accent/60"
              placeholder={streaming ? 'streaming…' : 'message…   (Shift+Enter for newline)'}
              value={input}
              onChange={(e) => { dictatedRef.current = false; setInput(e.target.value) }}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && speech.listening) {
                  // stopPropagation as well as preventDefault. App.tsx's
                  // window-level keydown handler also acts on Escape (close
                  // the compare rail, then the active slide panel), and
                  // preventDefault does NOT stop propagation — so without
                  // this the keystroke that stops the mic also closed the
                  // panel the agent had just opened. App.tsx now skips
                  // Escape for editable targets too; this is the near side of
                  // the same fix and keeps the behaviour correct on its own.
                  e.preventDefault()
                  e.stopPropagation()
                  speech.stop()
                  return
                }
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  onSend()
                }
              }}
              disabled={streaming}
              data-testid="chat-input"
            />
            {speech.listening && (
              <div
                className="text-[11px] text-muted px-1 pt-0.5 truncate"
                data-testid="chat-speech-interim"
                aria-live="polite"
              >
                {speech.interim ? `…${speech.interim}` : 'Listening…'}
              </div>
            )}
          </div>
          <button
            className="self-end px-3 py-1.5 text-xs rounded bg-accent text-bg disabled:opacity-50 max-w-[260px]"
            onClick={onSend}
            disabled={streaming || !input.trim() || notReady || !!mismatchLine}
            data-testid="chat-send"
            title={
              mismatchLine
                ? mismatchLine
                : notReady
                ? 'Add an API key first (Settings → Assistant)'
                : attachedFileIds.length > 0
                ? `Sending with ${attachedFileIds.length} file(s): ` +
                  attachedFileIds
                    .map((fid) => uploads.find((u) => u.file_id === fid)?.filename || fid)
                    .join(', ')
                : 'Send'
            }
          >
            {(() => {
              // Phase D polish #3 — show up to 2 filenames + "+N more"
              // instead of just the count, so the user sees what's
              // about to fly to the agent.
              if (attachedFileIds.length === 0) return 'Send'
              const names = attachedFileIds
                .map((fid) => uploads.find((u) => u.file_id === fid)?.filename)
                .filter((n): n is string => Boolean(n))
              if (names.length === 0) return `Send (📎${attachedFileIds.length})`
              if (names.length === 1) return `Send ▸ 📎 ${names[0]}`
              if (names.length === 2) return `Send ▸ 📎 ${names[0]} · ${names[1]}`
              return `Send ▸ 📎 ${names[0]} · ${names[1]} · +${names.length - 2} more`
            })()}
          </button>
        </div>
      </div>
      {/* Phase D polish #3 — first-send confirmation modal. Fires once
          per browser (localStorage[chat:firstSendAck]); after the user
          acknowledges the default-ON behaviour we never block again. */}
      {pendingSendText != null && (
        <div
          className="absolute inset-0 z-[200] bg-bg/80 backdrop-blur-sm flex items-center justify-center"
          data-testid="chat-first-send-modal"
          onClick={cancelPendingSend}
        >
          <div
            className="bg-bg-2 border border-border rounded-md p-4 max-w-md mx-4 shadow-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="text-sm font-medium text-text mb-2">
              Send with {pendingSendAttachIds.length} attachment{pendingSendAttachIds.length === 1 ? '' : 's'}?
            </div>
            <div className="text-[12px] text-muted mb-3 leading-relaxed">
              {'You\'re about to send '}
              <span className="italic">"{pendingSendText.length > 80 ? pendingSendText.slice(0, 80) + '…' : pendingSendText}"</span>
              {' with '}
              {pendingSendAttachIds.length === 1 ? 'this file' : `${pendingSendAttachIds.length} files`}{' attached:'}
            </div>
            <ul className="text-[11px] text-text mb-3 max-h-32 overflow-y-auto bg-bg rounded border border-border px-2 py-1">
              {pendingSendAttachIds.map((fid) => {
                const u = uploads.find((x) => x.file_id === fid)
                return (
                  <li key={fid} className="py-0.5">
                    {u ? `${_mimeIcon(u.mime)} ${u.filename}` : `📎 ${fid}`}
                  </li>
                )
              })}
            </ul>
            <div className="text-[10px] text-muted mb-3">
              This confirmation appears once per device. Toggle "Auto-uncheck
              after send" in the ⚙ menu if you'd rather review attachments
              before every send.
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                className="px-3 py-1.5 text-xs rounded bg-bg border border-border text-text hover:bg-bg-3/40"
                onClick={cancelPendingSend}
                data-testid="chat-first-send-cancel"
              >
                Cancel
              </button>
              <button
                className="px-3 py-1.5 text-xs rounded bg-bg-2 border border-border text-text hover:bg-bg-3/40"
                onClick={confirmSendWithoutFiles}
                data-testid="chat-first-send-without"
              >
                Send without files
              </button>
              <button
                className="px-3 py-1.5 text-xs rounded bg-accent text-bg hover:opacity-90"
                onClick={confirmSendWithAttachments}
                data-testid="chat-first-send-with"
              >
                Send with attachments
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
