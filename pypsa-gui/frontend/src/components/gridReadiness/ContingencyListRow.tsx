// "TSO contingency list" under Connection limits (grid-compliance 35): the grid operator's N-1 list, which the
// planning-criteria screen of the next campus run uses instead of the campus's own N-1. The file is matched
// against the saved campus on upload, so each element it cannot screen shows here, with its line, before the run.
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, errorText, type ContingencyList, type ContingencyReport } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'

const KEY = (project: string) => ['campusElectrical', 'contingency_list', project] as const
const STATE_KEY = (project: string) => ['campusElectrical', 'state', project] as const

/** The stored line: file name and upload date. */
export function storedLine(l: Extract<ContingencyList, { has_list: true }>): string {
  return `${l.filename} · uploaded ${l.uploaded_at.slice(0, 10)}`
}

/** The report in words: how many cases matched and how many elements were left out. */
export function reportLine(r: ContingencyReport): string {
  const n = r.unmatched.length
  const left = n === 0 ? 'every element matched' : `${n} ${n === 1 ? 'element' : 'elements'} left out`
  return `${r.matched} ${r.matched === 1 ? 'case' : 'cases'} matched · ${left}`
}

const kindOf = (e: unknown) =>
  (e as { response?: { data?: { detail?: { error_kind?: string } } } } | null)?.response?.data?.detail?.error_kind

export default function ContingencyListRow() {
  const project = useUIStore(s => s.currentProject) ?? ''
  const readOnly = useUIStore(s => s.readOnly)
  const qc = useQueryClient()
  const stored = useQuery({ queryKey: KEY(project), queryFn: () => campusApi.contingencyList(project),
    enabled: !!project, retry: false })
  const state = useQuery({ queryKey: STATE_KEY(project), queryFn: () => campusApi.state(project),
    enabled: !!project, retry: false })
  const hasRun = state.data?.results != null
  const fileRef = useRef<HTMLInputElement>(null)
  const mapRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [conmap, setConmap] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [changed, setChanged] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: KEY(project) }),
    qc.invalidateQueries({ queryKey: STATE_KEY(project) })])
  const upload = useMutation({
    mutationFn: () => campusApi.putContingencyList(project, file!, conmap),
    onMutate: () => setError(null),
    onSuccess: () => {
      setFile(null); setConmap(null); setChanged(true)
      if (fileRef.current) fileRef.current.value = ''
      if (mapRef.current) mapRef.current.value = ''
      return refresh()
    },
    onError: (e: unknown) => setError(errorText(e)),
  })
  const remove = useMutation({
    mutationFn: () => campusApi.deleteContingencyList(project),
    onMutate: () => setError(null),
    onSuccess: () => { setConfirming(false); setChanged(true); return refresh() },
    onError: (e: unknown) => setError(errorText(e)),
  })
  const l = stored.data
  const busy = upload.isPending || remove.isPending
  const unreadable = stored.isError && kindOf(stored.error) === 'campus_contingency_list_unreadable'
  const has = l?.has_list === true
  const outOfDate = hasRun && changed && state.data?.stale !== false
  return (
    <li data-testid="connection-limit-contingency_list" className="text-[12px]">
      <span className="font-semibold">TSO contingency list</span>
      {unreadable ? (
        <span className="block text-warn" data-testid="contingency-unreadable">
          {errorText(stored.error)}</span>
      ) : stored.isError ? (
        <span className="block text-warn" data-testid="contingency-error">
          TSO contingency list: the stored list could not be read.</span>
      ) : l?.has_list ? (
        <>
          <span className="block text-muted" data-testid="contingency-stored">{storedLine(l)}</span>
          <span className="block text-muted" data-testid="contingency-report">{reportLine(l.report)}</span>
          {l.report.unmatched.length > 0 && (
            <ul className="ml-4 list-disc text-[11px] text-warn" data-testid="contingency-unmatched">
              {l.report.unmatched.map((u, i) => (
                <li key={`${u.line}-${i}`}>Line {u.line}: {u.element}{u.reason_text ? `: ${u.reason_text}` : ''}</li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <span className="block text-muted" data-testid="contingency-empty">
          None: the planning screen uses the campus's own N-1.</span>
      )}
      {outOfDate && (
        <span className="block text-warn" data-testid="contingency-out-of-date">
          Out of date: the planning row reads out of date until you run the campus study again.</span>
      )}
      {!readOnly && (
        <>
          <div className="mt-1 flex flex-wrap items-center gap-1 text-[11px]">
            <span className="inline-flex items-center gap-1">
              <label className="text-muted" htmlFor="con-file">List:</label>
              <input id="con-file" ref={fileRef} type="file" accept=".con,.csv,text/csv"
                onChange={e => setFile(e.target.files?.[0] ?? null)} className="max-w-[14rem]" />
            </span>
            <span className="inline-flex items-center gap-1">
              <label className="text-muted" htmlFor="con-map">Label map (for a .con written with one):</label>
              <input id="con-map" ref={mapRef} type="file" accept=".csv,text/csv"
                onChange={e => setConmap(e.target.files?.[0] ?? null)} className="max-w-[14rem]" />
            </span>
          </div>
          <span className="block text-[11px] text-muted">
            A PSS/E .con file (with its .conmap.csv when it has one) or a .csv, up to 1 MB. It is matched against the saved campus.</span>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px]">
            <button type="button" disabled={!file || busy} onClick={() => upload.mutate()}
              className="rounded border border-border px-2 py-0.5 disabled:opacity-50">
              {has ? 'Replace the list' : 'Upload the list'}
            </button>
            {(has || unreadable) && !confirming && (
              <button type="button" disabled={busy} onClick={() => setConfirming(true)} className="underline">Remove</button>
            )}
            {(has || unreadable) && confirming && (
              <span role="group" aria-label="Remove the list" className="inline-flex items-center gap-2">
                <span>Remove the stored list?</span>
                <button type="button" disabled={busy} onClick={() => remove.mutate()} className="underline text-warn">Remove it</button>
                <button type="button" onClick={() => setConfirming(false)} className="underline">Keep it</button>
              </span>
            )}
          </div>
          {!busy && !file && (
            <span className="block text-[11px] text-muted" data-testid="contingency-disabled-reason">
              To upload: choose a list file.</span>
          )}
        </>
      )}
      {error && <p role="alert" className="text-[11px] text-warn" data-testid="contingency-upload-error">{error}</p>}
    </li>
  )
}
