import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { SiteAssumed } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { updateAsset } from '../../utils/assetWrite'
import { readOnlyMessage } from '../../utils/mutationGuard'
import { nk } from '../../utils/queryKeys'
import { blockerMessage } from '../../utils/blockerMessage'

const MAX_SHOWN = 5

/** ", with “hub” taken as the site" for the verdict's own line; empty when no side was assumed (E4-14). */
export function siteTakenText(rows: SiteAssumed[] | null | undefined): string {
  const names = [...new Set((rows ?? []).map(r => `“${r.site_bus}”`))]
  return names.length ? `, with ${names.join(' and ')} taken as the site` : ''
}

/** Under a reliability figure: which side of a grid link was taken as the site because nothing in the network
 *  says so, and one button per side that settles it. The marks are the bus's ordinary critical field.
 *  `marked`: a bus was marked since the study (`edited_cause`), so there is nothing left to choose. */
export function SiteAssumedNote({ rows, marked }: { rows: SiteAssumed[] | null | undefined; marked: boolean }) {
  if (!rows?.length) return null
  return (
    <div className="flex flex-col gap-2" data-testid="site-assumed">
      {rows.slice(0, MAX_SHOWN).map(row => <OneLink key={row.link} row={row} marked={marked} />)}
      {rows.length > MAX_SHOWN && (
        <p className="text-[11px] text-muted">and {rows.length - MAX_SHOWN} more links like these</p>
      )}
    </div>
  )
}

function OneLink({ row, marked }: { row: SiteAssumed; marked: boolean }) {
  const qc = useQueryClient()
  const project = useUIStore(s => s.currentProject)
  const viewer = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const mark = useMutation({
    mutationFn: (bus: string) => updateAsset(qc, project, 'buses', bus, { eh_critical: true }),
    // The study was made before this mark: its panel re-reads that it is out of date.
    onSuccess: () => qc.invalidateQueries({ queryKey: nk(project, 'results') }),
  })
  const sides = [
    { bus: row.site_bus, marks: row.site_mark },
    { bus: row.grid_bus, marks: row.grid_mark },
  ]
  const elsewhere = sides.filter(s => s.marks !== s.bus)
  return (
    <div className="rounded border border-border bg-panel px-3 py-2 text-[11px] text-text flex flex-col gap-1.5">
      <p>{row.text}{marked ? ' A bus is marked as critical now: run again to use it.' : ' Which one is the site?'}</p>
      {row.hub_study_differs && (
        <p className="text-warn">The hub study takes “{row.grid_bus}” as the site.</p>
      )}
      {!marked && <><div className="flex flex-wrap gap-2">
        {sides.map(s => (
          <button key={s.bus} type="button" disabled={viewer || mark.isPending || mark.isSuccess}
            title={viewer ? readOnlyMessage('viewer') ?? undefined : undefined}
            onClick={() => mark.mutate(s.marks)}
            className="rounded-[6px] border border-border-2 bg-bg px-2 py-1 text-[11px] font-semibold text-text hover:border-border-3 disabled:opacity-50 disabled:cursor-not-allowed">
            “{s.bus}” is the site
          </button>
        ))}
      </div>
      <p className="text-muted">
        This marks the bus as critical.
        {elsewhere.map(s => ` For “${s.bus}” it marks “${s.marks}”, the bus with the largest load on that side.`)}
        {' '}The hub study then also keeps the load on it supplied when the grid is lost. You can change the mark on the bus.
      </p></>}
      {mark.isError && <p role="alert" className="text-danger">{blockerMessage(mark.error)}</p>}
    </div>
  )
}
