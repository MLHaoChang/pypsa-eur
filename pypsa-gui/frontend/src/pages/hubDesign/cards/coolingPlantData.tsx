/** The cooling plant's data hooks and section 4's PUE with the plant on (DC 13 S2b). Kept apart
 *  from the block and its chart so the section-4 card stays light. */
import { useQuery } from '@tanstack/react-query'
import { campusApi, type CoolingPlantSpec, type DcCoolingPlantView } from '../../../api/campusElectrical'
import { openCoolingPlant } from '../../../layout/flowNavigation'
import { nk } from '../../../utils/queryKeys'
import { ESTIMATE_LINE, PUE_SET_BY_PLANT, fmtPue } from '../coolingPlantForm'
import { useDcSpec } from './DcSetupFields'

export const INPUT = 'h-6 rounded border border-border bg-bg px-1.5 text-xs text-text'

/** The stored block, or null with the plant off (undefined while the spec loads or on a non-DC project). */
export function useCoolingSpec(project: string | null | undefined): CoolingPlantSpec | null | undefined {
  const spec = useDcSpec(project) as ({ cooling?: CoolingPlantSpec | null } | null)
  return spec ? (spec.cooling ?? null) : undefined
}

/** The plant's outputs on the open project. Keyed under `results`, so a solve or an input edit re-reads it. */
export function useCoolingPlant(project: string | null | undefined, on: boolean) {
  return useQuery<DcCoolingPlantView>({
    queryKey: nk(project ?? '', 'results', 'dc_cooling_plant'),
    queryFn: () => campusApi.getDcCoolingPlant(project as string),
    enabled: !!project && on, retry: false,
  })
}

/** The first period's figures: the annual figure on a single-year project. */
export function firstPeriod(view: DcCoolingPlantView | undefined) {
  if (!view?.plant) return null
  const label = Object.keys(view.plant.periods)[0]
  return label == null ? null : view.plant.periods[label]
}

/** Section 4's PUE with the plant on (owner DC-COH-D1-COOL; UX 43 point 2): the field keeps its
 *  label and is disabled, showing the plant's PUE; a line under it links to the plant, with Back. */
export function PlantPueField({ project, label, origin = 'IT load' }: { project: string; label: string; origin?: string }) {
  const q = useCoolingPlant(project, true)
  const p = firstPeriod(q.data)
  const view = q.data && q.data.plant ? q.data : null
  const storage = (useCoolingSpec(project)?.storage_mwh_th ?? 0) > 0
  const estimate = !!view && view.run_state == null
  const outOfDate = view?.run_state === 'out_of_date'
  return (
    <div data-testid="dc-pue-plant" className="flex flex-col gap-0.5">
      <label className="flex items-center gap-2">
        <span className="w-28 text-muted">{label}</span>
        <input aria-label={label} data-testid="dc-pue-plant-value" className={`${INPUT} w-20 bg-bg-2 text-muted`} disabled readOnly
          value={p ? fmtPue(p.pue) : ''} />
        {estimate && <span className="text-muted" data-testid="dc-pue-estimate">
          {storage ? ESTIMATE_LINE : 'Estimate before the solve'}</span>}
        {outOfDate && <span className="text-muted" data-testid="dc-pue-out-of-date">Out of date</span>}
        {view?.run_state === 'not_compared' && <span className="text-muted" data-testid="dc-pue-not-checked">Not checked against the inputs</span>}
      </label>
      <button type="button" data-testid="dc-pue-set-by-plant" onClick={() => openCoolingPlant(origin)}
        className="self-start pl-[7.5rem] text-left text-link underline">
        {PUE_SET_BY_PLANT} ›
      </button>
    </div>
  )
}
