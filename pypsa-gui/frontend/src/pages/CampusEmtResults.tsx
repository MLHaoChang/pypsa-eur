// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, type EmtJudgment, type EmtJudgmentCase } from '../api/campusElectrical'
import { Btn, Tag } from '../components/PageKit'
import { incompleteResultWords } from './CampusModelAssignment'

/** Fixed sentences for what the backend refuses, each with a next step; no key, repr or exception reaches the user. */
const REFUSALS: Record<string, string> = {
  campus_results_too_many: 'Too many result files in one upload. Upload fewer files, or only the cases you ran.',
  campus_result_too_large: 'A result file is too large. Export a shorter time window from the EMT tool, then upload again.',
  campus_results_too_large: 'The result files are too large together. Upload fewer cases at a time.',
  campus_run_in_progress: 'A grid study is running. Upload again when it has finished.',
  campus_pack_results_link: "This case's results folder cannot be read. Download the PSS/E case again, then upload the results.",
  campus_judgment_unavailable: 'Judging EMT results is not available in this app.',
  campus_judgment_unreadable: 'The earlier judgment cannot be read. Upload the results again to judge them afresh.',
  campus_plant_ratings_mismatch: "The EMT results were run with other plant ratings than the campus declares. Run the EMT cases again with the campus's plant, then upload them.",
}
const REFUSAL_FALLBACK = 'The EMT results could not be judged. Check the files are the ones the EMT tool wrote for this case, then upload again.'

export function emtRefusal(err: unknown): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  const kind = detail && typeof detail === 'object' ? (detail as { error_kind?: unknown }).error_kind : undefined
  return (typeof kind === 'string' && REFUSALS[kind]) || REFUSAL_FALLBACK
}

const STATUS_TONE = { pass: 'ok', fail: 'err', unknown: 'neutral' } as const
const STATUS_WORD = { pass: 'pass', fail: 'fail', unknown: 'not judged' } as const
const statusOf = (s: string): keyof typeof STATUS_WORD => (s === 'pass' || s === 'fail' ? s : 'unknown')

/** "2 pass · 1 fail · 3 not judged"; an unknown status counts as not judged. */
export function emtCountLine(cases: EmtJudgmentCase[]): string {
  const n = { pass: 0, fail: 0, unknown: 0 }
  cases.forEach(c => { n[statusOf(c.status)] += 1 })
  return `${n.pass} pass · ${n.fail} fail · ${n.unknown} not judged`
}

/** The judgment header's `plant_ratings` (GC-28) in words: one fixed sentence per known value, never the raw value. */
const PLANT_MATCH = 'match campus plant '
const PLANT_WORDS: Record<string, string> = {
  'not checked: this campus does not declare its plant': 'Plant ratings: not checked, because the campus does not declare its plant.',
}
const PLANT_UNKNOWN = 'Plant ratings: not stated in this judgment.'

/** The plant-ratings line, or null when the pack carries no ratings (unrated packs show nothing). */
export function plantRatingsLine(text: string | null | undefined): string | null {
  if (!text) return null
  const unit = text.startsWith(PLANT_MATCH) ? text.slice(PLANT_MATCH.length) : ''
  if (unit) return `Plant ratings: from the campus's declared plant, unit ${unit}.`
  return PLANT_WORDS[text] ?? PLANT_UNKNOWN
}

/** The EMT results of one PSS/E bundle: upload the engineer's result files, judge again, read the judgment.
 *  The backend stores one judgment per run, so only the bundle it names shows it. */
/** A long case list folds after this many cases, behind "(N more) Show all". */
const FOLD_AFTER = 5

export function EmtResults({ name, bundle }: { name: string; bundle: string }) {
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [refusal, setRefusal] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  const judgment = useQuery({ queryKey: ['campus-judgment', name], queryFn: () => campusApi.judgment(name), retry: false })
  const done = (j: EmtJudgment) => { setRefusal(null); qc.setQueryData(['campus-judgment', name], j) }
  const upload = useMutation({ mutationFn: (files: File[]) => campusApi.uploadEmtResults(name, bundle, files), onSuccess: done, onError: e => setRefusal(emtRefusal(e)) })
  const judge = useMutation({ mutationFn: () => campusApi.judgeEmtPack(name, bundle), onSuccess: done, onError: e => setRefusal(emtRefusal(e)) })
  const busy = upload.isPending || judge.isPending
  const j = judgment.data
  const canJudge = !!j?.has_judgment  // a judgment of this or another bundle: the run holds results to judge again
  const mine = j?.has_judgment && j.bundle === bundle && j.cases ? j : null
  return (
    <div data-testid={`emt-${bundle}`} className="mt-1 ml-3 text-[12px]">
      <div className="flex items-center gap-2">
        <input ref={input} type="file" multiple hidden data-testid={`emt-files-${bundle}`}
          accept=".csv,.inf,.out,.txt"
          onChange={e => { const files = Array.from(e.target.files ?? []); e.target.value = ''; if (files.length) upload.mutate(files) }} />
        <Btn onClick={() => input.current?.click()} disabled={busy}
          title="The result files the EMT tool wrote for this case: .csv, .inf, .out and the .status.txt log. They replace any earlier upload for this case.">
          Upload EMT results
        </Btn>
        <Btn onClick={() => judge.mutate()} disabled={busy || !canJudge} title="Judge this case's stored results">{mine ? 'Judge again' : 'Judge'}</Btn>
        {!canJudge && !busy && <span className="text-muted">Upload EMT results first.</span>}
        <span role="status" data-testid={`emt-status-${bundle}`} className="text-muted">{upload.isPending ? 'Uploading and judging…' : judge.isPending ? 'Judging…' : ''}</span>
      </div>
      <p className="text-[11px] text-muted mt-0.5">Files: &lt;case id&gt;.csv, .inf, .out, .status.txt</p>
      {refusal && <p data-testid={`emt-refusal-${bundle}`} className="text-warn mt-1">{refusal}</p>}
      {judgment.isError && !mine && (
        <p className="text-warn mt-1">The EMT judgment could not be read. Try again in a moment.{' '}
          <Btn onClick={() => judgment.refetch()} disabled={judgment.isFetching}>Try again</Btn></p>
      )}
      {mine && (
        <div data-testid={`emt-judgment-${bundle}`} className="mt-1">
          {(mine.stale || mine.run_stale) && (
            <p data-testid={`emt-stale-${bundle}`} className="text-warn border border-warn/40 rounded px-3 py-2 mb-1">
              Out of date: the results or the run changed after this judgment. Judge again to update it.
            </p>
          )}
          {mine.cases!.length === 0 && <p data-testid={`emt-empty-${bundle}`} className="text-muted">This judgment has no cases, so nothing is judged.</p>}
          {incompleteResultWords(mine.header?.incomplete) && (
            <p data-testid={`emt-incomplete-${bundle}`} className="text-warn border border-warn/40 rounded px-3 py-2 mb-1">{incompleteResultWords(mine.header?.incomplete)}</p>
          )}
          <p data-testid={`emt-counts-${bundle}`} className="tabular-nums">{emtCountLine(mine.cases!)}</p>
          {plantRatingsLine(mine.header?.plant_ratings) && (
            <p data-testid={`emt-plant-${bundle}`} className="text-[11px] text-muted">{plantRatingsLine(mine.header?.plant_ratings)}</p>
          )}
          <p data-testid={`emt-key-${bundle}`} className="text-[11px] text-muted flex items-center gap-1.5 my-1">
            Key: <Tag tone="ok">pass</Tag> within the limits · <Tag tone="err">fail</Tag> outside a limit · <Tag>not judged</Tag> no usable result, the reason is given
          </p>
          <ul className="space-y-0.5">
            {(all ? mine.cases! : mine.cases!.slice(0, FOLD_AFTER)).map(c => {
              const s = statusOf(c.status)
              return (
                <li key={String(c.case_id)} data-testid={`emt-case-${bundle}-${c.case_id}`} className="flex items-baseline gap-2">
                  <span className="tabular-nums whitespace-nowrap">Case {c.case_id}</span>
                  <span className="shrink-0"><Tag tone={STATUS_TONE[s]}>{STATUS_WORD[s]}</Tag></span>
                  {c.detail ? <span className="text-muted">{c.detail}</span> : s === 'unknown' ? <span className="text-muted">{c.rows?.length ? 'Not every check of this case could be judged.' : 'No result file for this case.'}</span> : null}
                </li>
              )
            })}
          </ul>
          {mine.cases!.length > FOLD_AFTER && !all && (
            <button type="button" data-testid={`emt-show-all-${bundle}`} aria-expanded={false} className="text-text underline" onClick={() => setAll(true)}>({mine.cases!.length - FOLD_AFTER} more) Show all</button>
          )}
          {mine.judged_at && <p className="text-[11px] text-muted mt-1">Judged {mine.judged_at.slice(0, 16).replace('T', ' ')} UTC.</p>}
        </div>
      )}
      {!mine && !judgment.isError && j && (
        <p className="text-muted mt-1">No EMT results judged for this case yet.</p>
      )}
    </div>
  )
}
