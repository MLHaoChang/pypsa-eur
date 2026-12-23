// The rated current of a switchgear bay, one field per voltage level (owner decision BAY-RATING-1). A feeder above it
// gets more bays, so it decides the bay count, the equipment schedule and the investment. The value lives in the
// project's equipment library; the backend refuses a wrong one in words. Expert shows it with the library, Guided
// under the grid checks.
import { useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Save } from 'lucide-react'
import { campusApi, errorText, type BayLevel, type SwitchgearBays } from '../api/campusElectrical'
import { Btn, Field, Tag } from '../components/PageKit'
import { useUIStore } from '../store/uiStore'
import { ISLAND_SOURCE_WORDS } from './islandWords'

export const BAYS_KEY = (name: string) => ['campusElectrical', 'switchgearBays', name] as const

const INPUT = 'px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20'
const SOURCE: Record<string, string> = { ...ISLAND_SOURCE_WORDS, declared: 'Your value' }

const eur = (x: number) => x.toLocaleString('en-US')
const priceText = ([low, high]: [number, number]) => `${low === high ? eur(low) : `${eur(low)} to ${eur(high)}`} EUR per bay`
const asTyped = (l: BayLevel) => (l.i_rated_a == null ? '' : String(l.i_rated_a))

export default function CampusBayRatings({ name, onChanged, blocked }: {
  name: string
  /** Called after a save: the library is another one, and the study's results may now be out of date. */
  onChanged: () => unknown
  /** Why nothing can be saved here now, when that is so. */
  blocked?: string
}) {
  const viewer = useUIStore(s => s.readOnly && s.readOnlyReason === 'viewer')
  const qc = useQueryClient()
  const id = useId()
  const bays = useQuery({ queryKey: BAYS_KEY(name), queryFn: () => campusApi.switchgearBays(name), retry: false })
  const [typed, setTyped] = useState<Record<number, string>>({})
  const levels = bays.data?.levels ?? []
  const changed = levels.filter(l => l.vn_kv in typed && typed[l.vn_kv].trim() !== asTyped(l))
  const save = useMutation({
    mutationFn: () => campusApi.saveSwitchgearBays(name, changed.map(l => {
      const text = typed[l.vn_kv].trim()
      const amps = Number(text)
      return { vn_kv: l.vn_kv, i_rated_a: text === '' || !Number.isFinite(amps) ? null : amps }
    })),
    onSuccess: (d: SwitchgearBays) => { qc.setQueryData(BAYS_KEY(name), d); setTyped({}); onChanged() },
  })
  if (bays.isError) {
    // a stored library that cannot be used: the backend says why, and trying again does not help
    const refused = (bays.error as { response?: { status?: number } }).response?.status === 422
    return (
      <p className="text-[12px] text-danger mb-2">
        {refused ? errorText(bays.error) : 'The switchgear bays could not be read. Try again in a moment.'}
      </p>
    )
  }
  if (!bays.data) return null
  return (
    <div data-testid="switchgear-bays" className="mb-3">
      <div className="flex flex-wrap items-start gap-4">
        {levels.map(l => {
          const label = `Rated current per switchgear bay at ${l.vn_kv} kV (A)`
          return (
            <Field key={l.vn_kv} label={label} hint={<span id={`${id}-${l.vn_kv}`}>{priceText(l.price_eur_per_bay)}</span>}>
              <span className="inline-flex items-center gap-1.5">
                <input aria-label={label} className={`${INPUT} w-[90px]`} inputMode="decimal"
                       value={typed[l.vn_kv] ?? asTyped(l)} disabled={viewer || save.isPending}
                       aria-describedby={`${id}-${l.vn_kv} ${id}-refused`}
                       aria-invalid={save.isError && changed.includes(l)}
                       onChange={e => { save.reset(); setTyped(t => ({ ...t, [l.vn_kv]: e.target.value })) }} />
                {l.source === 'assumed' && <Tag tone="neutral">{SOURCE.assumed}</Tag>}
                {l.source && l.source !== 'assumed' && (
                  <span className="text-[11.5px] text-muted">{SOURCE[l.source] ?? 'Source not known'}</span>
                )}
              </span>
            </Field>
          )
        })}
      </div>
      <div className="flex flex-col gap-1 mt-2 text-[11.5px] text-muted">
        <p>
          Each transformer, cable, unit, compensation bank and the grid connection has one bay at its bus. If its
          current, with the study's margins, is higher than the rated current here, it gets more bays. Bays side by side
          share the current only when each has its own cable. A change applies to the next run of the grid study. Results
          from before are then out of date.
        </p>
        {levels.some(l => l.source === 'assumed') && (
          <p>Assumed: the price list behind the prices gives no rated current.</p>
        )}
        {levels.filter(l => l.i_rated_a == null).map(l => (
          <p key={`none-${l.vn_kv}`}>
            {l.differs
              ? `At ${l.vn_kv} kV the library has different rated currents. A value typed here replaces them all.`
              : `At ${l.vn_kv} kV no rated current is set, so the bay current is not checked.`}
          </p>
        ))}
        {levels.filter(l => l.price_unchanged).map(l => (
          <p key={`price-${l.vn_kv}`} className="text-warn">
            At {l.vn_kv} kV you changed the rated current, but the price per bay is still the library's.
            {l.price_unchanged === 'higher' && ' A bay with a higher rated current usually costs more, so the investment can be too low.'}
            {' '}Check the price in the equipment library (Expert).
          </p>
        ))}
        {bays.data.not_priced_kv.map(kv => (
          <p key={`unpriced-${kv}`} className="text-warn">Bays not priced at {kv} kV: the library has no switchgear there.</p>
        ))}
        {changed.length > 0 && blocked && <p>{blocked}</p>}
        {viewer && <p>You can view this project but not change it.</p>}
        {save.isError && <p id={`${id}-refused`} className="text-danger" role="alert">{errorText(save.error)}</p>}
      </div>
      {levels.length > 0 && (
        <div className="flex justify-end mt-2">
          <Btn onClick={() => save.mutate()} disabled={changed.length === 0 || save.isPending || viewer || !!blocked}>
            <Save size={13} /> Save rated currents
          </Btn>
        </div>
      )}
    </div>
  )
}
