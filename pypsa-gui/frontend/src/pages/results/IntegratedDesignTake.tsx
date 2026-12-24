// “Use this design”: the units of the stored design become the project's own. The list before the click, and why there is
// none, is the backend's (`services/integrated_design/take.py`); it takes in exactly the list that was shown.
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { designTakeKey, integratedDesignApi, type IntegratedDesign, type TakeList } from '../../api/integratedDesign'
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

const note = 'text-[11.5px] leading-snug text-muted'

function Changes({ list, marks }: { list: Extract<TakeList, { ready: true }>; marks: string }) {
  const staged = list.adds.rows.some(r => r.year)
  const cell = 'py-1 pl-4'
  return (
    <>
      <p className="text-[13px] font-semibold text-text">{list.headline}</p>
      <p className={note}>{marks}</p>
      {list.adds.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-[12px] text-text" data-testid="take-adds">
            <caption className="sr-only">The units that come into the project</caption>
            <thead><tr className="text-[11px] text-muted">
              <th scope="col" className="text-left font-medium">New units</th>
              <th scope="col" className={`${cell} text-right font-medium`}>Number</th>
              <th scope="col" className={`${cell} text-right font-medium`}>Size of each</th>
              <th scope="col" className={`${cell} text-right font-medium`}>Together</th>
              {staged && <th scope="col" className={`${cell} text-right font-medium`}>Bought in</th>}
              <th scope="col" className={`${cell} text-right font-medium`}>Price of all</th>
            </tr></thead>
            <tbody>{list.adds.rows.map((r, i) => (
              <tr key={i} className="border-t border-border/60">
                <th scope="row" className="py-1 text-left font-semibold">{r.name}</th>
                {[r.units.toLocaleString('en-US'), r.size, r.together, ...(staged ? [r.year] : []), r.price].map((x, k) =>
                  <td key={k} className={`${cell} whitespace-nowrap text-right font-mono tabular-nums`}>{x}</td>)}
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

/** The button below the answer, and the question with the list. Nothing for a design that the project cannot take. */
export function TakeDesign({ project, design }: { project: string; design: IntegratedDesign }) {
  const qc = useQueryClient()
  const readOnly = useUIStore(s => s.readOnly)
  const [open, setOpen] = useState(false)
  const [unsaved, setUnsaved] = useState(false)
  const place = useRef<HTMLDivElement>(null)
  const taken = useRef(false)
  const list = useQuery({
    queryKey: designTakeKey(project), queryFn: () => integratedDesignApi.takeList(project),
    enabled: open, retry: false, staleTime: 0, gcTime: 0, refetchOnWindowFocus: false,
  })
  const take = useMutation({
    mutationFn: async (seen: string) => {
      await integratedDesignApi.take(project, seen)
      // The settings for running without the grid are in their file already; the network gets there with a save.
      return saveProjectQuietly(project)
    },
    onSuccess: saved => {
      setUnsaved(!saved)
      taken.current = true
      setOpen(false)
      invalidateNetworkQueries(qc, project)
    },
    // The project may have changed since the list was made: the new list is what can be agreed to now.
    onError: () => void list.refetch(),
  })
  // The button that had the focus is gone then: the keyboard stays on the page.
  useEffect(() => {
    if (taken.current && design.taken_at) { taken.current = false; place.current?.focus() }
  }, [design.taken_at])
  const shown = list.isFetching ? undefined : list.data
  const close = () => { if (!take.isPending) { setOpen(false); take.reset() } }
  return (
    <div ref={place} tabIndex={-1} className="focus:outline-none">
      {unsaved && <p role="alert" className="text-[12px] text-warn">{USE_NOT_SAVED}</p>}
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
            {take.isError && <p role="alert" className="text-[12px] text-warn">{said(take.error, USE_FAILED)}</p>}
            {list.isFetching && <p role="status" className="text-[12px] text-muted">Reading what changes…</p>}
            {list.isError && !list.isFetching && <p role="alert" className="text-[12px] text-warn">{said(list.error, USE_LIST_FAILED)}</p>}
            {shown && !list.isError && (shown.ready
              ? <Changes list={shown} marks={design.answer?.marks.map(m => m.text).join(' · ') ?? ''} />
              : <p role="alert" className="text-[12px] text-text">{shown.reason}</p>)}
          </div>
          <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
            <Btn autoFocus disabled={take.isPending} onClick={close}>{shown && !shown.ready ? 'Close' : 'Cancel'}</Btn>
            <Btn variant="primary" disabled={!shown?.ready || list.isError || take.isPending} onClick={() => shown?.ready && take.mutate(shown.seen)}>
              {take.isPending ? 'Putting it in…' : USE_DESIGN}
            </Btn>
          </div>
        </Dialog>
      )}
    </div>
  )
}
