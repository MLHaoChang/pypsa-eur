// What the integrated design still needs, before its start: everything at once, each with the place that puts it right.
// The reasons are the backend's own sentences (`api/integratedDesign.ts`, `DesignCheck`).
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { designCheckKey, integratedDesignApi, type DesignCheck, type PlaceId } from '../../api/integratedDesign'
import { Btn } from '../../components/PageKit'
import { useUIStore } from '../../store/uiStore'
import { saveProjectQuietly } from '../../utils/projectActions'

export const CHECK_READING = 'Checking what the run needs…'
export const CHECK_FAILED = 'The app could not check whether something is missing. The start checks it again.'
export const CHECK_NOTHING = 'Nothing is missing for a run.'
export const CHECK_OF_SAVED = 'The project has changes that are not saved. This check is of the project as it was saved last.'
export const CHECK_OPEN = 'These do not stop the run, but because of them the goal may stay undecided:'
export const CHECK_NOT_SAVED = 'The project could not be saved, so this check is still of the earlier one.'
/** As many of a list at once; the rest behind a button. */
const AT_FIRST = 5

const note = 'text-[11.5px] leading-snug text-muted'

/** The app checks only a few projects at once and turns the others away for a moment. */
const CHECK_AGAIN_MS = 3000
const isBusy = (error: unknown) =>
  (error as { response?: { data?: { detail?: { error_kind?: string } } } } | null)?.response?.data?.detail?.error_kind === 'integrated_design_busy'

/** Read again after each edit of the project, as the stored result (`useIntegratedDesign`). */
export const useDesignCheck = (project: string, on: boolean) => useQuery({
  queryKey: designCheckKey(project), queryFn: () => integratedDesignApi.check(project), enabled: on, staleTime: 0, retry: false,
  refetchInterval: q => (on && isBusy(q.state.error) ? CHECK_AGAIN_MS : false),
})

function Reasons({ of, openPlace }: { of: DesignCheck['reasons']; openPlace: (id: PlaceId) => void }) {
  const [all, setAll] = useState(false)
  return (
    <>
      <ul className="flex flex-col">
        {of.slice(0, all ? undefined : AT_FIRST).map(({ input, why, where }) => (
          <li key={`${input} ${why}`} className="border-t border-border/60 py-1.5 text-[12px] leading-snug text-text">
            <span className="font-semibold">{input}:</span> {why}{' '}
            {where && <button type="button" className="text-[11px] text-link underline underline-offset-2" onClick={() => openPlace(where.id)}>{where.name} ›</button>}
          </li>
        ))}
      </ul>
      {!all && of.length > AT_FIRST && <Btn className="self-start" onClick={() => setAll(true)}>Show all {of.length}</Btn>}
    </>
  )
}

export function IntegratedCheck({ project, openPlace }: { project: string; openPlace: (id: PlaceId) => void }) {
  const qc = useQueryClient()
  const readOnly = useUIStore(s => s.readOnly)
  const { data, error, refetch } = useDesignCheck(project, true)
  const save = useMutation({
    mutationFn: () => saveProjectQuietly(project),
    onSettled: () => qc.invalidateQueries({ queryKey: designCheckKey(project) }),
  })
  if (error && !isBusy(error)) return <p className="flex flex-wrap items-center gap-2 text-[12px] text-warn">{CHECK_FAILED} <Btn onClick={() => void refetch()}>Check again</Btn></p>
  // One that was turned away is on its way too: what it found before is of an earlier state.
  if (!data || error) return <p className={note}>{CHECK_READING}</p>
  const stops = data.reasons.filter(x => x.blocks)
  const open = data.reasons.filter(x => !x.blocks)
  return (
    <section aria-label="What the run needs" data-testid="integrated-check" className="flex flex-col gap-2">
      {data.saved === false && (
        <p className="flex flex-wrap items-center gap-2 text-[12px] text-warn">
          {CHECK_OF_SAVED}{!readOnly && <Btn disabled={save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save and check again'}</Btn>}
        </p>
      )}
      {data.saved === false && save.data === false && <p role="alert" className="text-[12px] text-warn">{CHECK_NOT_SAVED}</p>}
      <p role="status" className={`text-[12px] ${stops.length ? 'font-semibold text-danger' : 'text-muted'}`}>
        {stops.length ? `The run cannot start. ${stops.length === 1 ? 'One thing is' : `${data.more ? 'At least ' : ''}${stops.length} things are`} in its way:` : open.length ? CHECK_OPEN : CHECK_NOTHING}
      </p>
      {stops.length > 0 && <Reasons of={stops} openPlace={openPlace} />}
      {stops.length > 0 && open.length > 0 && <p className="text-[12px] text-muted">{CHECK_OPEN}</p>}
      {open.length > 0 && <Reasons of={open} openPlace={openPlace} />}
      {data.more > 0 && <p className={note}>And {data.more} more.</p>}
      {/* Several sentences of the list ask for it; with unsaved changes the button above saves first. */}
      {(stops.length > 0 || data.saved == null) && (readOnly || data.saved !== false) && <Btn className="self-start" onClick={() => void refetch()}>Check again</Btn>}
    </section>
  )
}
