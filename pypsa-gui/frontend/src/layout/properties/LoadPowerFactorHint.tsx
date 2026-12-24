import { useQuery } from '@tanstack/react-query'
import { assetSchemaApi } from '../../api/assetSchema'
import type { LoadPfUnused, LoadReactiveBasis } from '../../api/types'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'

const typedPf = (text: string | undefined) => (text ?? '').trim()
/** Whether the field holds something that is not a power factor. */
export const badLoadPf = (text: string | undefined) => {
  const t = typedPf(text)
  return t !== '' && !(Number(t) > 0 && Number(t) <= 1)
}
const num = (pf: number) => String(Number(Math.abs(pf).toFixed(3)))

/** What the load flow does with the field, from what the backend says counts without it (`basis`). */
export function loadPfHint(text: string | undefined, qSet: string | undefined, basis?: LoadReactiveBasis | LoadPfUnused): { text: string; warn?: boolean } | null {
  if (badLoadPf(text)) return { text: 'Enter a number above 0 and up to 1.', warn: true }
  const typed = typedPf(text) !== ''
  if (basis && 'unused' in basis) return typed ? { text: `Not used: this load is ${basis.unused}.`, warn: true } : null
  // The reactive demand as it stands in this form, saved or not; an hourly series counts before it.
  const own = basis?.source === 'project' && basis.series && !basis.file_zero ? 'series' : Number(qSet) ? 'value' : null
  if (typed && own) {
    return { text: `Not used: this load has its own reactive demand, which counts first. ${own === 'series'
      ? 'Remove its hourly series' : 'Set that to 0'} to use the power factor.`, warn: true }
  }
  if (own) return { text: 'Not needed: this load has its own reactive demand.' }
  if (!basis) return null
  if (basis.file_zero) {
    return { text: typed ? 'The grid file gives this load 0 MVAr. The value here is used.' : 'From the grid file: 0 MVAr.' }
  }
  if (basis.source === 'campus file' && basis.pf != null) {
    if (!typed) return { text: `From the campus file: ${num(basis.pf)}` }
    return num(basis.pf) === num(Number(text)) ? null
      : { text: `The campus file says ${num(basis.pf)} for this load. The value here is used.` }
  }
  return typed || basis.source !== 'assumed' || basis.pf == null ? null : { text: `Assumed: ${num(basis.pf)}` }
}

/** The line under "Power factor of this load" (LOAD-PF-3): the field itself never shows a number nobody typed. */
export function LoadPowerFactorHint({ load, text, qSet }: { load: string; text?: string; qSet?: string }) {
  const project = useUIStore(s => s.currentProject)
  const { data } = useQuery({
    queryKey: nk(project, 'loads', 'reactive', load), queryFn: () => assetSchemaApi.units('Load', load), refetchOnMount: 'always',
  })
  const hint = loadPfHint(text, qSet, data?.reactive ?? undefined)
  return hint && (
    <div role="note" data-testid="load-pf-hint" className={`col-span-2 -mt-0.5 text-[10px] ${hint.warn ? 'text-warn' : 'text-muted'}`}>
      {hint.text}
    </div>
  )
}
