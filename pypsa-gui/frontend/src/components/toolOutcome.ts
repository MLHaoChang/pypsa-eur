/**
 * Issue 04 (S1b): the chat tool line for a result that carries the backend's
 * `_outcome` (an independent, identity-checked read of the job). The mark
 * follows that outcome, never a blanket ✓.
 */
import type { ExportedSnapshot } from '../api/io'
import {
  ACTIVITY_STATUS_WORDS, TOOL_OUTCOME_DENIED_DETAIL_WORDS, TOOL_OUTCOME_DENIED_REASON_WORDS, TOOL_OUTCOME_FAILED_REASON_WORDS, TOOL_OUTCOME_PARTIAL_REASON_WORDS, TOOL_OUTCOME_STOPPING_REASON_WORDS, TOOL_OUTCOME_REASON_WORDS,
} from './activityWords'

/** Every outcome the backend's `_outcome.outcome` may carry (harness/outcomes.py). */
export const TOOL_OUTCOMES = [
  'submitted', 'running', 'cancel_requested', 'completed', 'partial',
  'failed', 'cancelled', 'denied', 'uncertain', 'unverified',
] as const
export type ToolOutcome = (typeof TOOL_OUTCOMES)[number]

const IN_FLIGHT: ReadonlySet<string> = new Set(['submitted', 'running', 'cancel_requested'])

export interface ToolOutcomeMark {
  outcome: ToolOutcome
  /** "…" in flight, ✓ completed, ✕ failed, "–" otherwise. */
  glyph: '…' | '✓' | '✕' | '–'
  /** Lowercase word from ACTIVITY_STATUS_WORDS. */
  word: string
  tone: 'text' | 'warn' | 'muted'
  inFlight: boolean
}

export interface ToolOutcomeBlock {
  outcome: string; job_id: string | null; reason: string | null
  /** A write's read-back counts (issue 04 S2), when the result carries them. */
  counts?: { requested: number; done: number; extra?: number } | null
  /** An export's rows the file format cannot hold, by class (AA04-P11), when named. */
  notCarried?: Record<string, number> | null
}

/** What a write tool's read-back counts (issue 04 S2): "3 of 5 updated". */
const WRITE_VERBS: Record<string, string> = {
  bulk_update_components: 'updated', batch_create_components: 'added',
  delete_component: 'deleted', batch_delete_components: 'deleted',
  // Issue 04 S3: an import counts the file's rows found in the network.
  import_network_nc: 'imported', import_csv_bundle: 'imported', import_excel: 'imported',
  import_matpower: 'imported', import_uploaded_network: 'imported',
}

const count = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0

function countsOf(raw: unknown): ToolOutcomeBlock['counts'] {
  const { requested, done, extra } = (raw ?? {}) as Record<string, unknown>
  if (!(count(requested) && count(done) && done <= requested)) return null
  return count(extra) && extra > 0 ? { requested, done, extra } : { requested, done }
}

function notCarriedOf(raw: unknown): Record<string, number> | null {
  const rows = (raw as { not_carried_rows?: unknown } | null | undefined)?.not_carried_rows
  if (!rows || typeof rows !== 'object' || Array.isArray(rows)) return null
  const out = Object.fromEntries(Object.entries(rows).filter(([, n]) => count(n) && n > 0))
  return Object.keys(out).length ? out as Record<string, number> : null
}

/** A component class as plain words, singular or plural: "StorageUnit" → "storage unit(s)". */
function classNoun(cls: string, n: number): string {
  if (cls === 'series') return 'time series'
  const words = cls.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/_/g, ' ').toLowerCase()
  if (n === 1) return words
  return /(s|x|ch|sh)$/.test(words) ? `${words}es` : words.replace(/([^aeiou])y$/, '$1ie') + 's'
}

/** What an export left out, in words (AA04-P11): "the MATPOWER format cannot hold 2 stores · 1 time series". Null when nothing. */
export function notCarriedWords(block: ToolOutcomeBlock): string | null {
  if (toolOutcomeMark(block.outcome).outcome !== 'completed' || !block.notCarried) return null
  return `the MATPOWER format cannot hold ${rowsInWords(block.notCarried)}`
}

/** The export pages' sentence about the same rows. Null when nothing is left out. */
export function matpowerLeftOutSentence(rows: Record<string, number>): string | null {
  const items = Object.entries(rows).filter(([, n]) => n > 0).map(([cls, n]) => `${n} ${classNoun(cls, n)}`)
  if (!items.length) return null
  return `Not in the file: ${items.length < 2 ? items[0] : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`}.`
}

/** Which snapshot the MATPOWER case holds, when the network has more than one, and what in it is no result. */
export function matpowerSnapshotSentence(at: ExportedSnapshot | null): string | null {
  if (!at) return null
  const run = at.period == null ? 'the run did not build' : `the run did not build by ${at.period}`
  return [hourSentence(at),
    at.assumed_output && 'Generators without a fixed output are set to half of what they can deliver in that hour; this is not a result.',
    at.solved_sizes ? 'Sizes are the ones the last run chose.' : at.extendable && 'Sizes are the entered ones, because there is no up-to-date run. Run the project first to get the sizes it chooses.',
    at.not_built && `${at.not_built} ${at.not_built === 1 ? `part that ${run} is` : `parts that ${run} are`} switched off in the file.`]
    .filter(Boolean).join(' ') || null
}

/** The loads with a gap in the hour of the MATPOWER case. Null when there is none. */
export function matpowerGapSentence(at: ExportedSnapshot | null): string | null {
  const gaps = at?.loads_without_figure
  return gaps ? `${gaps} ${gaps === 1 ? 'load has' : 'loads have'} no figure for that hour; what is missing counts as 0.` : null
}

/** The branches that the MATPOWER case does not limit, though the network has a number for them. Null when there is none. */
export function matpowerNoLimitSentence(at: ExportedSnapshot | null): string | null {
  const [assumed, zero] = [at?.assumed_ratings ?? 0, at?.unrated ?? 0]
  const branches = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`
  return [assumed && `${branches(assumed, 'branch has', 'branches have')} only an assumed rating; the file gives ${assumed === 1 ? 'it' : 'them'} no limit.`,
    zero && `${branches(zero, 'line has', 'lines have')} a rating of 0, which in this format is no limit; the file names ${zero === 1 ? 'it' : zero > 5 ? 'the first five' : 'them'}.`]
    .filter(Boolean).join(' ') || null
}

function hourSentence(at: ExportedSnapshot): string | null {
  if (at.snapshots < 2) return null
  const period = at.period == null ? '' : ` of period ${at.period}`
  const hour = `${at.snapshot.replace('T', ' ').replace(/:00$/, '')}${period}`
  return `The file holds one of ${at.snapshots} time steps: ${hour}, with ${at.highest ? 'the highest demand,' : 'a demand of'} ${+at.demand_mw.toFixed(2)} MW.`
}

function rowsInWords(rows: Record<string, number>): string {
  return Object.entries(rows).map(([cls, n]) => `${n} ${classNoun(cls, n)}`).join(' · ')
}

/** The tools whose ordinary-turn result always carries `_outcome` (backend harness/outcomes.py JOB_TOOLS). */
export const JOB_TOOLS: ReadonlySet<string> = new Set(['run_simulation', 'run_ac_pf_stage', 'wait_for_job', 'abort_simulation'])

/**
 * A result cut by the backend (`{_truncated, preview}`) keeps `_outcome` only
 * as the start of the preview text: read that leading object strictly.
 */
function outcomeFromPreview(preview: string): unknown {
  const head = '{"_outcome": '
  if (!preview.startsWith(head) || preview[head.length] !== '{') return null
  let depth = 0
  let inString = false
  for (let i = head.length; i < preview.length; i++) {
    const c = preview[i]
    if (inString) {
      if (c === '\\') i++
      else if (c === '"') inString = false
    } else if (c === '"') inString = true
    else if (c === '{') depth++
    else if (c === '}' && --depth === 0) {
      try { return JSON.parse(preview.slice(head.length, i + 1)) } catch { return null }
    }
  }
  return null
}

/**
 * The `_outcome` block of a tool result. The handler's own fields are never
 * read. A job tool's returned result whose block is missing, malformed or of
 * a version other than 1 or 2 reads uncertain (fail closed); no result, or any other tool
 * without a block, gives null.
 */
export function toolOutcomeOf(result: unknown, tool?: string): ToolOutcomeBlock | null {
  const r = result as { _outcome?: unknown; _truncated?: unknown; preview?: unknown } | null | undefined
  const raw = r?._outcome ?? (r?._truncated === true && typeof r.preview === 'string' ? outcomeFromPreview(r.preview) : null)
  if (raw && typeof raw === 'object') {
    const { version, outcome, job_id: jobId, reason, counts } = raw as Record<string, unknown>
    // Version 2 (issue 11 S2) only adds 'unverified', so a stored version-1 block reads as before.
    if ((version === 1 || version === 2) && typeof outcome === 'string') {
      return { outcome, job_id: typeof jobId === 'string' && jobId ? jobId : null,
        reason: typeof reason === 'string' ? reason : null, counts: countsOf(counts),
        ...(notCarriedOf(counts) ? { notCarried: notCarriedOf(counts) } : {}) }
    }
  }
  if (raw != null || (result != null && tool !== undefined && JOB_TOOLS.has(tool))) {
    return { outcome: 'uncertain', job_id: null, reason: 'unreadable' }
  }
  return null
}

/** The mark for one outcome; an unknown outcome string reads as uncertain (fail closed). */
export function toolOutcomeMark(outcome: string): ToolOutcomeMark {
  const known = (TOOL_OUTCOMES as readonly string[]).includes(outcome) ? outcome as ToolOutcome : 'uncertain'
  const word = ACTIVITY_STATUS_WORDS[known].toLowerCase()
  if (IN_FLIGHT.has(known)) return { outcome: known, glyph: '…', word, tone: 'text', inFlight: true }
  if (known === 'completed') return { outcome: known, glyph: '✓', word, tone: 'text', inFlight: false }
  if (known === 'failed') return { outcome: known, glyph: '✕', word, tone: 'warn', inFlight: false }
  return { outcome: known, glyph: '–', word, tone: 'muted', inFlight: false }
}

/** Plain words for why an outcome is unknown, partly done or denied, or null when the reason adds nothing. */
export function toolOutcomeReasonWord(outcome: string, reason: string | null, tool?: string): string | null {
  if (!reason) return null
  const state = toolOutcomeMark(outcome).outcome
  if (state === 'partial') return TOOL_OUTCOME_PARTIAL_REASON_WORDS[reason] ?? null
  if (state === 'denied') return TOOL_OUTCOME_DENIED_REASON_WORDS[reason] ?? null
  if (state === 'failed') return TOOL_OUTCOME_FAILED_REASON_WORDS[reason] ?? null
  if (state === 'cancel_requested') return TOOL_OUTCOME_STOPPING_REASON_WORDS[reason] ?? null
  if (state !== 'uncertain') return null
  return TOOL_OUTCOME_REASON_WORDS[reason] ?? null
}

/**
 * A refusal's backend message as plain Details text (issue 04 S4a), or null.
 * A kind in TOOL_OUTCOME_DENIED_DETAIL_WORDS always reads its fixed text.
 * Python repr quotes around a name are dropped ('names' → names). A message
 * that still names a refusal kind, or is the confirmation gate's echo of the
 * raw decision ("deny on confirmation for …"), is withheld whole: its reason
 * is already on the line in words.
 */
export function refusalDetail(message: string | null | undefined, kind: string): string | null {
  if (Object.prototype.hasOwnProperty.call(TOOL_OUTCOME_DENIED_DETAIL_WORDS, kind)) return TOOL_OUTCOME_DENIED_DETAIL_WORDS[kind]
  const text = (message ?? '').trim().replace(/'([\w.[\]]+)'/g, '$1')
  if (!text || /\bon confirmation for\b/.test(text)) return null
  const words = new Set(text.match(/\w+/g))
  return [kind, ...Object.keys(TOOL_OUTCOME_DENIED_REASON_WORDS)].some(k => words.has(k)) ? null : text
}

/** "3 of 5" for a partly done write that carries its counts, else null. */
export function toolOutcomeCount(tool: string, block: ToolOutcomeBlock): string | null {
  if (toolOutcomeMark(block.outcome).outcome !== 'partial' || !block.counts || !(tool in WRITE_VERBS)) return null
  return `${block.counts.done} of ${block.counts.requested}`
}

/**
 * A write that also changed what it was not asked to (issue 04 S4b,
 * `extra_edits`), count first when known (UX (11)): "2 extra changes it was
 * not asked to make", or with a short write "3 of 5 updated · 2 extra changes".
 * Null for any other block.
 */
export function extraEditsWords(tool: string, block: ToolOutcomeBlock): string | null {
  if (toolOutcomeMark(block.outcome).outcome !== 'partial' || block.reason !== 'extra_edits') return null
  const words = TOOL_OUTCOME_PARTIAL_REASON_WORDS.extra_edits
  const extra = block.counts?.extra
  const extras = extra ? `${extra} extra change${extra === 1 ? '' : 's'}` : null
  const c = block.counts
  const short = c && c.done < c.requested && tool in WRITE_VERBS ? `${c.done} of ${c.requested} ${WRITE_VERBS[tool]}` : null
  if (extras) return short ? `${short} · ${extras}` : `${extras} it was not asked to make`
  return short ? `${short} · ${words}` : words
}

/** The transcript line: `<glyph> <tool> (<word>[: <reason> | : <n> of <m> <verb>])`. */
export function toolOutcomeLine(tool: string, block: ToolOutcomeBlock): string {
  const mark = toolOutcomeMark(block.outcome)
  const why = extraEditsWords(tool, block) ?? notCarriedWords(block) ?? toolOutcomeReasonWord(block.outcome, block.reason, tool)
  const n = toolOutcomeCount(tool, block)
  const detail = why ?? (n ? `${n} ${WRITE_VERBS[tool]}` : null)
  return `${mark.glyph} ${tool} (${mark.word}${detail ? `: ${detail}` : ''})`
}

interface OutcomeMessage {
  id: string; role: string; tool_name?: string; tool_result?: unknown; ts: number; origin_project?: string | null
}

export interface CurrentToolOutcome {
  mark: ToolOutcomeMark; ts: number; why: string | null
  /** "3 of 5" and its verb for a partly done write; null otherwise. */
  count?: { text: string; verb: string; rest: number } | null
}

/**
 * What one tool line shows now. An in-flight outcome gives way to the newest
 * later `_outcome` read of the SAME job id in the transcript (the backend's
 * identity-checked read; no guess from unrelated status) in the same project;
 * a line never takes an earlier read, and a null job id never matches. With no later read
 * it stays as it was at its own time, which the caller words "as of HH:MM".
 */
export function currentToolOutcome(
  messages: ReadonlyArray<OutcomeMessage>, index: number,
): CurrentToolOutcome | null {
  const own = messages[index]
  const block = own && own.role === 'tool' ? toolOutcomeOf(own.tool_result, own.tool_name) : null
  if (!own || !block) return null
  let current = block
  let ts = own.ts
  if (toolOutcomeMark(block.outcome).inFlight && block.job_id) {
    for (let i = index + 1; i < messages.length; i++) {
      const later = messages[i]
      if (later.role !== 'tool' || (later.origin_project ?? null) !== (own.origin_project ?? null)) continue
      const next = toolOutcomeOf(later.tool_result, later.tool_name)
      if (next && next.job_id === block.job_id) {
        current = next
        ts = later.ts
      }
    }
  }
  const n = own.tool_name ? toolOutcomeCount(own.tool_name, current) : null
  const why = (own.tool_name ? extraEditsWords(own.tool_name, current) : null)
    ?? notCarriedWords(current)
    ?? toolOutcomeReasonWord(current.outcome, current.reason, own.tool_name)
  return { mark: toolOutcomeMark(current.outcome), ts, why,
    count: n && own.tool_name && current.counts
      ? { text: n, verb: WRITE_VERBS[own.tool_name], rest: current.counts.requested - current.counts.done } : null }
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "14:02" in the viewer's clock, or "4 Nov 14:02" for an earlier day ("as of 14:02"). */
export function outcomeClock(ts: number, now: number = Date.now()): string {
  const d = new Date(ts)
  const n = new Date(now)
  const time = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  const sameDay = d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate()
  return sameDay ? time : `${d.getDate()} ${MONTHS[d.getMonth()]} ${time}`
}

/** The words after the glyph: the word, plus "as of HH:MM" while in flight, or why it is unknown. */
export function toolOutcomeWords(current: CurrentToolOutcome, now?: number): string {
  if (current.mark.inFlight) return `${current.mark.word} as of ${outcomeClock(current.ts, now)}`
  if (current.why) return `${current.mark.word}: ${current.why}`
  return current.count ? `${current.mark.word}: ${current.count.text} ${current.count.verb}` : current.mark.word
}
