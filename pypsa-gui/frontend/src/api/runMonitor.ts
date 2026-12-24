// Study harness issue 08: the plan card's run monitor (backend
// `services/run_monitor.py`, `/api/chat/runs/{task_id}`). Every call is a
// user's click or the open plan card's own refresh; none is a tool call.
import { client } from './client'
import type { RevisionDraft } from './reports'

export interface GateRule {
  rule: string; verdict: 'pass' | 'fail' | string; fact: string
  value: unknown; unit?: string; reason?: string
}
export interface RunStage {
  stage: string; status: 'pending' | 'active' | 'passed' | 'failed' | 'skipped' | string
  reason?: string; gate?: GateRule[]
  /** Loop round n of N, once the loop stages send it (issues 04 and 05). */
  loop?: { round: number; of: number }
}
export interface EnvelopeEdit {
  tool: string
  target: { component: string; name: string; attr: string }
  bounds?: { min?: number; max?: number; rel?: number }
  enum?: (string | number)[]
}
/** SH-26: a gap the run may fill. A plan-state `library_tariff` gap also carries the Library
    tariffs held now; an older stored envelope carries none of these fields. */
export interface EnvelopeGap {
  tool: string
  target: { component: string; name: string; attr: string }
  source: { kind: string }
  held?: { name: string; version: number | string | null; hash: string }[] | null
  held_state?: 'held' | 'none' | 'unreadable' | 'unnamed'
}
export interface EnvelopeRun { tool: string; kind?: string }
export interface EnvelopeBudget { solves: number; rounds: number; wall_time_h: number }
/** GK B (33) P5a: the reliability goal a plain run's LOLE rule judges against,
 *  as the card shows it; `value` null when only a default is set. */
export interface EnvelopeGoal { value: number | null; unit: 'h/yr'; source: string }
export interface Envelope {
  id: string; state: 'proposed' | 'granted' | 'expired' | 'revoked' | 'exhausted'
  expires_at: string | null
  edits: EnvelopeEdit[]; gaps?: EnvelopeGap[]; runs: EnvelopeRun[]; budget: EnvelopeBudget
  research: { allowed: boolean; cost_cap_eur: number }
  notify: { email: boolean }
  used: number; refused: number
  goal?: EnvelopeGoal
  /** Issue 21: the project this run creates from the intake, bound to the intake's digest. */
  setup?: EnvelopeSetup | null
}
export interface EnvelopeSetup { tool: string; template: string; name: string; params_digest: string }
/** Issue 21: one intake row as the plan card shows it (`run_intake.card_view`). */
export interface IntakeRow {
  index: number; param: string; label: string; write?: string; value: unknown; unit: string | null
  status: 'proposed' | 'confirmed' | 'struck' | 'conflict' | string
  source: string; from_document: boolean; mapped: boolean
}
export interface IntakeDefault { param: string; value: unknown; preset_default: true }
export interface RunIntake {
  card: { rows: IntakeRow[]; defaults: IntakeDefault[]; site?: string }
  /** What a grant sends back as `envelope_decision.intake_digest`; never computed here. */
  digest: string; missing: unknown[]; request?: string
}
/** The run session's live card: the same payload the chat's
 *  `tool_pending_confirmation` frame carries, plus its session. */
export interface RunCard {
  tool_use_id: string; tool_name: string; args: Record<string, unknown>; safety_tier: string
  confirmation_token: string; ttl_seconds: number; session_id: string; expires_at_epoch_ms: number
  edit_card?: unknown; sweep_card?: unknown
}
export type UnattendedBlock = 'runner_off' | 'no_provider' | 'locked' | 'no_notice'
/** A researched value as its card shows it (study harness issue 09): a
 *  `sourced` row carries its page and verbatim quote; an `unverified source`
 *  never does, and can only be rejected. */
export interface ResearchRow {
  row: string; gap: string; unit: string; basis: string
  /** A point value, or null for an explore gap's sourced range (issue 29). */
  value: number | null; range?: { low: number; high: number }
  status: 'proposed' | 'confirmed' | 'rejected'; jurisdiction?: string
  /** The server's word: this row may be used (proposed and verified). */
  confirmable: boolean
  source: 'sourced' | 'unverified source'
  url?: string; title?: string; quote?: string; fetched_at?: string; reason?: string
}
export interface ResearchStep { stage: string; status: string; gaps: string[]; kind?: string }
/** A run button that can work now (`run_monitor._actions`), in this order. */
export type RunAction = 'pause' | 'resume' | 'stop'
export interface RunMonitorView {
  task_id: string; title: string; status: string
  run: {
    profile: string; mode: string; status: string; stage: string; reason?: string; model_problem?: string
    gate_due?: boolean; next_stage?: string | null; stages: RunStage[]
    waiting?: { kind: string; ref: string }
    /** LC-48e: the answered run's resume was refused; it waits for the chat's active task, named as the 409 names it. */
    held?: { kind: string; active: { kind: string; id: string; title: string | null; status: string }; since: string }
    intake?: RunIntake
    /** The agent loop's ending (issue 25); `notice` is the email about it, once claimed. */
    loop?: { ended?: string; notice?: { sent: boolean | null; error?: 'send_failed' | 'no_address' | 'no_mailer' | 'uncertain' | string } }
  }
  paused_at_card?: string
  brief_stale?: string
  envelope?: Envelope
  monitor: {
    budgets: {
      cost_eur: { used: number; limit: number; unmetered: boolean }
      solves?: { used: number; of: number }
      expires_at?: string
      /** The send ledger (issue 24): sends that count at their upper bound because their usage was lost. */
      reserved?: { unit: 'eur' | 'output_tokens' | 'total_tokens'; spent: number; open: number; at_bound: number }
      /** Research spend against the envelope's research cap (issue 09). */
      research_eur?: { used: number; limit: number }
    }
    unattended: { available: boolean; reason?: UnattendedBlock }
    email: { available: boolean }
    /** The run buttons that can work now, in the fixed order pause, resume, stop. */
    actions?: RunAction[]
    card?: RunCard
    waiting?: { kind: string; ref: string }
    research?: { rows: ResearchRow[]; steps: ResearchStep[] }
    /** Study harness 14 S-C: the PPA price step's card lines and the price or its state, in words. */
    ppa?: RunPpaPrice
    /** SH-07d: the run's draft rows, oldest first. */
    revision_drafts?: RevisionDraft[]
    /** SH-07d: the report a draft may be asked for now, with the server's limits;
     *  `may_act` is false for a viewer of the project. */
    revision_report?: { report_id: string; max_requests: number; in_flight: string[]; may_act: boolean }
  }
}

/** `harness.run_ppa.monitor`: every string is the backend's own words. */
export interface RunPpaPrice {
  title: string
  lines: string[]
  state: 'priced' | 'not_evaluated' | 'out_of_date' | 'pending'
  text: string
}

const base = (taskId: string) => `/chat/runs/${encodeURIComponent(taskId)}`

export async function getRun(taskId: string): Promise<RunMonitorView> {
  return (await client.get<RunMonitorView>(`${base(taskId)}/view`)).data
}

/** The user has the plan card open: a card the run waits on is issued now. */
export async function presentRun(taskId: string): Promise<void> {
  await client.post(`${base(taskId)}/present`)
}

export async function pauseRun(taskId: string): Promise<RunMonitorView> {
  return (await client.post<RunMonitorView>(`${base(taskId)}/pause`)).data
}

/** `profileId`: the model the card named, for a run that stopped because its own can't be used. */
export async function resumeRun(taskId: string, sessionId: string | null, profileId?: string | null): Promise<RunMonitorView> {
  return (await client.post<RunMonitorView>(`${base(taskId)}/resume`,
    { ...(sessionId ? { session_id: sessionId } : {}), ...(profileId ? { profile_id: profileId } : {}) })).data
}

/** The research card's Use this value or Reject: settles one source row. */
export async function decideResearch(taskId: string, rowId: string,
  verdict: 'confirmed' | 'rejected'): Promise<RunMonitorView> {
  return (await client.post<RunMonitorView>(`${base(taskId)}/research`, { row_id: rowId, verdict })).data
}

export async function stopRun(taskId: string): Promise<RunMonitorView> {
  return (await client.post<RunMonitorView>(`${base(taskId)}/stop`)).data
}
