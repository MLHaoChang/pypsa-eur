// “Use this design”: the units of the stored design become the project's own. The list before the click, and why there is
// none, is the backend's (`services/integrated_design/take.py`); it takes in exactly the list that was shown.
import { Fragment, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { designTakeKey, integratedDesignApi, type DesignAnswer, type IntegratedDesign, type TakeList } from '../../api/integratedDesign'
import { Dialog } from '../../components/Dialog'
import { Btn } from '../../components/PageKit'
import { useUIStore } from '../../store/uiStore'
import { invalidateNetworkQueries, saveProjectQuietly } from '../../utils/projectActions'
import { said } from '../hubDesign/IntegratedRun'
import { More } from './IntegratedDesignTables'

export const USE_DESIGN = 'Use this design'
export const USE_ABOUT = 'Puts the units of this design into the project. You see the whole list first.'
export const USE_LIST_FAILED = 'The list of changes could not be read. Try again in a moment.'
export const USE_FAILED = 'The design was not put into the project. Try again.'
export const USE_NOT_SAVED = 'The design is in the project, but the app could not save it. Save the project now.'

export const USE_UNKNOWN = 'No answer came, so it is not known whether the design is in the project. This page is reading it again.'
export const USE_NOT_YET = 'No answer came, and the design is not in the project so far. Look at the list again before you repeat it.'
export const USE_READ_ONLY = 'This project is read-only now.'
/** The sentence on the result page that says so. */
export const DESIGN_TAKEN = 'design-taken-now'
const CANCEL = 'design-take-cancel'

const answered = (error: unknown) => (error as { response?: unknown } | null)?.response != null

const note = 'text-[11.5px] leading-snug text-muted'

/** A verdict that has to be seen before the click. */
const OPEN_MARKS = ['not_reached', 'not_decided', 'check_fails']

function Changes({ list, marks }: { list: Extract<TakeList, { ready: true }>; marks: DesignAnswer['marks'] }) {
  const staged = list.adds.rows.some(r => r.year)
  const cell = 'py-1 pl-4'
  const wide = 'max-sm:hidden' // number times size: it can go in a narrow window
  return (
    <>
      <p className="text-[13px] font-semibold text-text">{list.headline}</p>
      <p className={note} data-testid="take-marks">{marks.map((m, i) => (
        <Fragment key={m.id}>{i > 0 && ' · '}<span className={OPEN_MARKS.includes(m.id) ? 'font-semibold text-warn' : ''}>{m.text}</span></Fragment>
      ))}</p>
      {list.adds.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-[12px] text-text" data-testid="take-adds">
            <caption className="sr-only">The units that come into the project</caption>
            <thead><tr className="text-[11px] text-muted">
              <th scope="col" className="text-left font-medium">New units</th>
              <th scope="col" className={`${cell} text-right font-medium`}>Number</th>
              <th scope="col" className={`${cell} text-right font-medium`}>Size of each</th>
              <th scope="col" className={`${cell} ${wide} text-right font-medium`}>Together</th>
              {staged && <th scope="col" className={`${cell} text-right font-medium`}>Bought in</th>}
              <th scope="col" className={`${cell} text-right font-medium`}>Price of all</th>
            </tr></thead>
            <tbody>{list.adds.rows.map((r, i) => (
              <tr key={i} className="border-t border-border/60">
                <th scope="row" className="py-1 text-left font-semibold">{r.name}</th>
                {[r.units.toLocaleString('en-US'), r.size, r.together, ...(staged ? [r.year] : []), r.price].map((x, k) =>
                  <td key={k} className={`${cell} ${k === 2 ? wide : ''} whitespace-nowrap text-right font-mono tabular-nums`}>{x}</td>)}
              </tr>
            ))}</tbody>
          </table>
          <More of={list.adds} what="units" />
        </div>
      )}
      {list.budget && <p className="text-[12px] text-warn">{list.budget}</p>}
      {list.holds.rows.length > 0 && (
        <div data-testid="take-holds">
          <h3 className="text-[12px] font-semibold text-text">Units that the project could size until now</h3>
          <ul className={`mt-1 flex list-disc flex-col gap-0.5 pl-4 ${note}`}>{list.holds.rows.map((x, i) => <li key={i}>{x}</li>)}</ul>
          <More of={list.holds} what="units" />
        </div>
      )}
      <div className="flex flex-col gap-1 text-[12px] text-text">{list.notes.map(x => <p key={x}>{x}</p>)}</div>
    </>
  )
}

/** The button below the answer, for a design that is current. The question behind it has the list, or says why the
 *  project cannot take the design. */
export function TakeDesign({ project, design }: { project: string; design: IntegratedDesign }) {
  const qc = useQueryClient()
  const readOnly = useUIStore(s => s.readOnly)
  const lastSaved = useUIStore(s => s.lastSavedByProject[project])
  const [open, setOpen] = useState(false)
  // The save time when a save failed: the warning ends with the next save that works.
  const [failedAfter, setFailedAfter] = useState<{ saved?: string } | null>(null)
  const list = useQuery({
    queryKey: designTakeKey(project), queryFn: () => integratedDesignApi.takeList(project),
    enabled: open, retry: false, staleTime: 0, gcTime: 0, refetchOnWindowFocus: false,
  })
  // The settings for running without the grid are in their file already; the network gets there with a save.
  const save = useMutation({
    mutationFn: () => saveProjectQuietly(project),
    onMutate: () => setFailedAfter(null),
    onSuccess: ok => { if (!ok) setFailedAfter({ saved: useUIStore.getState().lastSavedByProject[project] }) },
  })
  const take = useMutation({
    mutationFn: (seen: string) => integratedDesignApi.take(project, seen),
    onSuccess: () => { setOpen(false); save.mutate() },
    // It may have gone in although no answer came, or the project changed since the list was made: read all again.
    onSettled: () => invalidateNetworkQueries(qc, project),
  })
  const { isPending, isError, reset } = take
  const { mutate: saveNow } = save
  // No answer came, but the design is in the project.
  const inAfterAll = open && isError && design.taken_at != null
  useEffect(() => {
    if (inAfterAll) { setOpen(false); reset(); saveNow() }
  }, [inAfterAll, reset, saveNow])
  const asked = useRef(false)
  // The button that had the focus is gone then: the sentence that replaces it takes it, and is read out.
  useEffect(() => {
    if (open) { asked.current = true; return }
    if (!asked.current || !design.taken_at) return
    asked.current = false
    document.getElementById(DESIGN_TAKEN)?.focus()
  }, [open, design.taken_at])
  const shown = list.isFetching ? undefined : list.data
  const close = () => { if (!isPending) { setOpen(false); reset() } }
  return (
    <>
      {save.isPending && <p role="status" className="text-[12px] text-muted">Saving the project…</p>}
      {failedAfter && failedAfter.saved === lastSaved && design.taken_at && <p role="alert" className="text-[12px] text-warn">{USE_NOT_SAVED}</p>}
      {design.state === 'current' && !design.taken_at && !readOnly && (
        <div className="flex flex-wrap items-center gap-3" data-testid="design-take">
          <Btn variant="primary" onClick={() => setOpen(true)}>{USE_DESIGN}</Btn>
          <span className={note}>{USE_ABOUT}</span>
        </div>
      )}
      {open && (
        <Dialog open onClose={close} title={`${USE_DESIGN}?`} dismissOnBackdrop={false}
          panelClassName="flex max-h-[85vh] w-[680px] max-w-[95vw] flex-col overflow-hidden rounded-xl border border-border bg-bg shadow-2xl">
          <h2 aria-hidden className="border-b border-border px-4 py-3 text-[14px] font-semibold text-text">{USE_DESIGN}?</h2>
          <div className="flex flex-col gap-3 overflow-y-auto px-4 py-3">
            {isError && <p role="alert" className="text-[12px] text-warn">{answered(take.error) ? said(take.error, USE_FAILED) : list.isFetching ? USE_UNKNOWN : USE_NOT_YET}</p>}
            {list.isFetching && <p role="status" className="text-[12px] text-muted">Reading what changes…</p>}
            {list.isError && !list.isFetching && <p role="alert" className="text-[12px] text-warn">{said(list.error, USE_LIST_FAILED)}</p>}
            {shown && !list.isError && (shown.ready
              ? <Changes list={shown} marks={design.answer?.marks ?? []} />
              : <p role="alert" className="text-[12px] text-text">{shown.reason}</p>)}
            {readOnly && <p role="alert" className="text-[12px] text-warn">{USE_READ_ONLY}</p>}
          </div>
          <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
            {/* It keeps the focus while the other button is off, so that the keyboard stays in the question. */}
            <Btn id={CANCEL} autoFocus aria-disabled={isPending} onClick={close}>{shown && !shown.ready ? 'Close' : 'Cancel'}</Btn>
            {shown?.ready !== false && (
              <Btn variant="primary" disabled={!shown?.ready || list.isError || isPending || readOnly}
                onClick={() => { if (shown?.ready) { document.getElementById(CANCEL)?.focus(); take.mutate(shown.seen) } }}>
                {isPending ? 'Putting it in…' : USE_DESIGN}
              </Btn>
            )}
          </div>
        </Dialog>
      )}
    </>
  )
}
