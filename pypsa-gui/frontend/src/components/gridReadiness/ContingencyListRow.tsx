// "TSO contingency list" under Connection limits (grid-compliance 35): the grid operator's N-1 list, which the
// planning-criteria screen of the next campus run uses instead of the campus's own N-1. The file is matched
// against the saved campus on upload, so each element it cannot screen shows here, with its line, before the run.
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, errorText, type ContingencyList, type ContingencyReport } from '../../api/campusElectrical'
import { Btn } from '../PageKit'
import { useUIStore } from '../../store/uiStore'
import { LIVE_STUDY_EDIT } from '../../hooks/useLiveStudyRunning'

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

/** The one label for the list: the drawer's title and the Guided Site card's line. */
export const CONTINGENCY_LIST_LABEL = 'TSO contingency list'

const SHOWN_AT_FIRST = 5

const kindOf = (e: unknown) =>
  (e as { response?: { data?: { detail?: { error_kind?: string } } } } | null)?.response?.data?.detail?.error_kind

export default function ContingencyListRow() {
  const project = useUIStore(s => s.currentProject) ?? ''
  const readOnly = useUIStore(s => s.readOnly)
  const qc = useQueryClient()
  const stored = useQuery({ queryKey: KEY(project), queryFn: () => campusApi.contingencyList(project),
    enabled: !!project, retry: false })
  const fileRef = useRef<HTMLInputElement>(null)
  const mapRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [conmap, setConmap] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: KEY(project) }),
    qc.invalidateQueries({ queryKey: STATE_KEY(project) })])
  const upload = useMutation({
    mutationFn: () => campusApi.putContingencyList(project, file!, conmap),
    onMutate: () => setError(null),
    onSuccess: () => {
      setFile(null); setConmap(null)
      if (fileRef.current) fileRef.current.value = ''
      if (mapRef.current) mapRef.current.value = ''
      return refresh()
    },
    onError: (e: unknown) => setError(errorText(e)),
  })
  const remove = useMutation({
    mutationFn: () => campusApi.deleteContingencyList(project),
    onMutate: () => setError(null),
    onSuccess: () => { setConfirming(false); return refresh() },
    onError: (e: unknown) => setError(errorText(e)),
  })
  const l = stored.data
  const busy = upload.isPending || remove.isPending
  const unreadable = stored.isError && kindOf(stored.error) === 'campus_contingency_list_unreadable'
  const has = l?.has_list === true
  const note = l?.out_of_date_note
  const unmatched = l?.has_list ? l.report.unmatched : []
  const visible = open ? unmatched : unmatched.slice(0, SHOWN_AT_FIRST)
  const status = upload.isPending ? 'Uploading and matching…' : remove.isPending ? 'Removing…' : ''
  return (
    <li data-testid="connection-limit-contingency_list" className="text-[12px]">
      <span className="font-semibold">{CONTINGENCY_LIST_LABEL}</span>
      {unreadable ? (
        <span className="block text-warn" data-testid="contingency-unreadable">
          {errorText(stored.error)}</span>
      ) : stored.isError ? (
        <span className="block text-warn" data-testid="contingency-error">
          The TSO contingency list could not be read. Try again in a moment.{' '}
          <Btn onClick={() => stored.refetch()} disabled={stored.isFetching}>Try again</Btn></span>
      ) : l?.has_list ? (
        <>
          <span className="block text-muted" data-testid="contingency-stored">{storedLine(l)}</span>
          <span className="block text-muted" data-testid="contingency-report">{reportLine(l.report)}</span>
          {unmatched.length > 0 && (
            <>
              <ul className="ml-4 list-disc text-[11px] text-warn" data-testid="contingency-unmatched">
                {visible.map((u, i) => (
                  <li key={`${u.line}-${i}`}>Line {u.line} “{u.element}”{u.reason_text ? `: ${u.reason_text}` : ''}</li>
                ))}
              </ul>
              {unmatched.length > SHOWN_AT_FIRST && (
                <button type="button" className="ml-4 text-[11px] text-link underline underline-offset-2"
                  data-testid="contingency-unmatched-toggle" onClick={() => setOpen(o => !o)}>
                  {open ? '▾ Show fewer' : `▸ (${unmatched.length - SHOWN_AT_FIRST} more) Show all`}
                </button>
              )}
            </>
          )}
        </>
      ) : (
        <span className="block text-muted" data-testid="contingency-empty">
          None: the planning screen uses the campus's own N-1.</span>
      )}
      {note && (
        <span className="block text-warn" data-testid="contingency-out-of-date">{note}</span>
      )}
      {!readOnly && (
        <>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px]">
            <input ref={fileRef} type="file" hidden data-testid="contingency-file" accept=".con,.csv,text/csv"
              onChange={e => setFile(e.target.files?.[0] ?? null)} />
            <Btn onClick={() => fileRef.current?.click()} disabled={busy}>Choose the list</Btn>
            <span className="text-muted" data-testid="contingency-file-name">{file ? `${file.name} chosen` : 'No list chosen'}</span>
            <input ref={mapRef} type="file" hidden data-testid="contingency-map" accept=".csv,text/csv"
              onChange={e => setConmap(e.target.files?.[0] ?? null)} />
            <Btn onClick={() => mapRef.current?.click()} disabled={busy}
              title="The .conmap.csv written with a .con that carries a label map">Choose the label map</Btn>
            <span className="text-muted" data-testid="contingency-map-name">{conmap ? `${conmap.name} chosen` : 'No label map chosen'}</span>
          </div>
          <span className="block text-[11px] text-muted">
            A PSS/E .con file (with its .conmap.csv when it has one) or a .csv, up to 1 MB. It is matched against the saved campus.</span>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px]">
            <Btn disabled={!file || busy} onClick={() => upload.mutate()}>{has ? 'Replace the list' : 'Upload the list'}</Btn>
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
            <span role="status" data-testid="contingency-status" className="text-muted">{status}</span>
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

/** Guided's read-only line on the Site card: what is stored, its report and the out-of-date sentence, and Edit › into the field drawer. */
export function ContingencyListSummary({ onEdit, liveStudy }: { onEdit: () => void; liveStudy: boolean }) {
  const project = useUIStore(s => s.currentProject) ?? ''
  const readOnly = useUIStore(s => s.readOnly)
  const stored = useQuery({ queryKey: KEY(project), queryFn: () => campusApi.contingencyList(project),
    enabled: !!project, retry: false })
  if (stored.isError || stored.data == null) return null
  const l = stored.data
  return (
    <li data-testid="hub-site-contingency-list" className="flex flex-wrap items-center gap-2 text-[12px]">
      <span className="flex-1 min-w-[16rem]">
        {CONTINGENCY_LIST_LABEL}:{' '}
        <span className="text-text">{l.has_list ? `${storedLine(l)} · ${reportLine(l.report)}` : 'none'}</span>
        {l.out_of_date_note && <span className="block text-warn">{l.out_of_date_note}</span>}
      </span>
      {!readOnly && (
        <button type="button" data-testid="hub-site-contingency-list-edit" disabled={liveStudy} onClick={onEdit}
          className="shrink-0 text-[11px] text-text underline disabled:opacity-50">Edit ›</button>
      )}
      {!readOnly && liveStudy && (
        <span data-testid="hub-site-contingency-list-paused" className="basis-full text-[11px] text-muted">{LIVE_STUDY_EDIT}</span>
      )}
    </li>
  )
}
