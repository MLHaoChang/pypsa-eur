/**
 * The run estimate under a `wait_for_job` / `solve_queue_list` tool row (run
 * progress slice 6, PR B). Only the estimate's plain words and its basis, as
 * sentences: never a run id or a number of seconds (UX 35 condition 5).
 */

import type { SolveJobKind } from '../../api/solveQueue'
import { RUN_NAME } from '../../utils/runStatus'

const ESTIMATE_TOOLS = new Set(['wait_for_job', 'solve_queue_list'])

function sentence(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  const t = raw.trim()
  if (!t) return null
  // A clause chain ("2 runs ahead of yours; each takes about 4 min") reads as
  // separate sentences on the row (UX 35 condition 6).
  return t.split(/\s*;\s*/).filter(Boolean).map(c => {
    const s = c[0].toUpperCase() + c.slice(1)
    return /[.!?]$/.test(s) ? s : `${s}.`
  }).join(' ')
}

function estimateLine(estimate: unknown): string | null {
  if (!estimate || typeof estimate !== 'object') return null
  const e = estimate as { state?: unknown; words?: unknown; basis?: unknown }
  if (e.state !== 'known' && e.state !== 'unknown') return null
  const words = sentence(e.words)
  if (!words) return null
  const basis = e.state === 'known' ? sentence(e.basis) : null
  return basis ? `${words} ${basis}` : words
}

/** The lines a tool result shows: one per job with an estimate to read. */
export function estimateLines(toolName: string | undefined, result: unknown): string[] {
  if (!toolName || !ESTIMATE_TOOLS.has(toolName) || !result || typeof result !== 'object') return []
  const r = result as { estimate?: unknown; jobs?: unknown }
  if (toolName === 'wait_for_job') {
    const line = estimateLine(r.estimate)
    return line ? [line] : []
  }
  if (!Array.isArray(r.jobs)) return []
  // Several runs can wait at once: each line leads with its run's name (UX 36 nit 1).
  return r.jobs.flatMap((j) => {
    if (!j || typeof j !== 'object') return []
    const job = j as { estimate?: unknown; kind?: unknown }
    const line = estimateLine(job.estimate)
    if (!line) return []
    const name = RUN_NAME[(typeof job.kind === 'string' ? job.kind : 'solve') as SolveJobKind] ?? 'Run'
    return [`${name}: ${line}`]
  })
}

export function RunEstimateLine({ toolName, result }: { toolName?: string; result: unknown }) {
  const lines = estimateLines(toolName, result)
  if (lines.length === 0) return null
  return (
    <div className="mt-0.5 font-sans text-[11px] text-muted" data-testid="chat-tool-estimate">
      {lines.map((l, i) => <div key={i}>{l}</div>)}
    </div>
  )
}
