// The rated current of a switchgear bay, one field per voltage level, and its price, one per short-circuit rating
// (owner decision BAY-RATING-1). A feeder above the rated current gets more bays, so both decide the equipment schedule
// and the investment. The values live in the project's equipment library; the backend refuses a wrong one in words.
// Expert shows them with the library, Guided under the grid checks.
import { useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Save } from 'lucide-react'
import { campusApi, errorText, type BayChanges, type SwitchgearBays } from '../api/campusElectrical'
import { Btn, Field, Tag } from '../components/PageKit'
import { useUIStore } from '../store/uiStore'
import { ISLAND_SOURCE_WORDS } from './islandWords'

export const BAYS_KEY = (name: string) => ['campusElectrical', 'switchgearBays', name] as const

const INPUT = 'px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20'
const SOURCE: Record<string, string> = { ...ISLAND_SOURCE_WORDS, literature: 'Published source', declared: 'Your value' }

const asTyped = (x: number | null) => (x == null ? '' : String(x))
/** The number of a field, null when it is empty or no number. Commas may stand between groups of three digits. */
const asNumber = (typed: string) => {
  const text = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(typed) ? typed.replaceAll(',', '') : typed
  return text === '' || !Number.isFinite(Number(text)) ? null : Number(text)
}
const ratingKey = (kv: number) => `rating ${kv}`
const priceKey = (id: string) => `price ${id}`
const listed = (words: string[]) => (words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`)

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
  const [typed, setTyped] = useState<Record<string, string>>({})
  const levels = bays.data?.levels ?? []
  const isChanged = (key: string, value: number | null) => key in typed && typed[key].trim() !== asTyped(value)
  const changes: BayChanges = {
    levels: levels.filter(l => isChanged(ratingKey(l.vn_kv), l.i_rated_a))
      .map(l => ({ vn_kv: l.vn_kv, i_rated_a: asNumber(typed[ratingKey(l.vn_kv)].trim()) })),
    prices: levels.flatMap(l => l.prices).filter(p => isChanged(priceKey(p.id), p.price_eur))
      .map(p => ({ id: p.id, price_eur: asNumber(typed[priceKey(p.id)].trim()) })),
  }
  const changed = changes.levels.length + changes.prices.length > 0
  const save = useMutation({
    mutationFn: (what: BayChanges) => campusApi.saveSwitchgearBays(name, what),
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
  const field = (key: string, kv: number, label: string, value: number | null, source: string | null, width: string) => (
    <Field key={key} label={label}>
      <span className="inline-flex items-center gap-1.5">
        <input aria-label={`${label}, ${kv} kV`} className={`${INPUT} ${width}`} inputMode="decimal"
               value={typed[key] ?? asTyped(value)} disabled={viewer || save.isPending}
               aria-describedby={`${id}-refused`} aria-invalid={save.isError && isChanged(key, value)}
               onChange={e => { save.reset(); setTyped(t => ({ ...t, [key]: e.target.value })) }} />
        {source === 'assumed' && <Tag tone="neutral">{SOURCE.assumed}</Tag>}
        {source && source !== 'assumed' && (
          <span className="text-[11.5px] text-muted">{SOURCE[source] ?? 'Source not known'}</span>
        )}
      </span>
    </Field>
  )
  return (
    <div data-testid="switchgear-bays" className="mb-3">
      <div className="flex flex-col gap-3">
        {levels.map(l => (
          <div key={l.vn_kv} role="group" aria-label={`Switchgear bays at ${l.vn_kv} kV`} className="flex flex-col gap-2">
            <p className="text-[12px] font-semibold text-text">{l.vn_kv} kV</p>
            {field(ratingKey(l.vn_kv), l.vn_kv, 'Rated current per switchgear bay (A)', l.i_rated_a, l.source, 'w-[90px]')}
            <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
              {l.prices.map(p => field(priceKey(p.id), l.vn_kv,
                `Price per bay for ${p.ik_rated_ka} kA (${bays.data.currency})`, p.price_eur, p.source, 'w-[90px]'))}
            </div>
          </div>
        ))}
      </div>
      <div className="flex flex-col gap-1 mt-2 text-[11.5px] text-muted">
        <p>
          Each transformer, cable, unit, compensation bank and the grid connection has one bay at its bus. If its
          current, with the study's margins, is higher than the rated current here, it gets more bays. Bays side by side
          share the current only when each has its own cable. A change applies to the next run of the grid study. Results
          from before are then out of date.
        </p>
        <p>
          The price depends on the short-circuit current the bay withstands (kA), which the study chooses for each
          busbar. Prices are in {bays.data.currency} of {bays.data.price_year}.
        </p>
        {levels.some(l => l.source === 'assumed') && (
          <p>Rated currents marked Assumed: the price list behind the prices gives none.</p>
        )}
        {levels.filter(l => l.i_rated_a == null).map(l => (
          <p key={`none-${l.vn_kv}`}>
            {l.differs
              ? `At ${l.vn_kv} kV the library has different rated currents. A value typed here replaces them all.`
              : `At ${l.vn_kv} kV no rated current is set, so the bay current is not checked.`}
          </p>
        ))}
        {levels.map(l => ({ kv: l.vn_kv, kept: l.prices.filter(p => p.still_library) })).filter(x => x.kept.length > 0).map(x => (
          <p key={`price-${x.kv}`} className="text-warn">
            At {x.kv} kV you changed the rated current, but the price per bay for {listed(x.kept.map(p => `${p.ik_rated_ka} kA`))} is
            still the library's.
            {x.kept.some(p => p.still_library === 'higher') && ' A bay with a higher rated current usually costs more, so the investment can be too low.'}
            {' '}Type your own price, or{' '}
            <button type="button" className="underline disabled:opacity-50" disabled={viewer || save.isPending || changed || !!blocked}
                    onClick={() => save.mutate({ levels: [], prices: x.kept.map(p => ({ id: p.id, price_eur: p.price_eur })) })}>
              keep the library's price at {x.kv} kV as yours
            </button>.
            {changed && !blocked && ' Save your changes first.'}
          </p>
        ))}
        {bays.data.not_priced_kv.map(kv => (
          <p key={`unpriced-${kv}`} className="text-warn">Bays not priced at {kv} kV: the library has no switchgear there.</p>
        ))}
        {changed && blocked && <p>{blocked}</p>}
        {viewer && <p>You can view this project but not change it.</p>}
        {save.isError && <p id={`${id}-refused`} className="text-danger" role="alert">{errorText(save.error)}</p>}
      </div>
      {levels.length > 0 && (
        <div className="flex justify-end mt-2">
          <Btn onClick={() => save.mutate(changes)} disabled={!changed || save.isPending || viewer || !!blocked}>
            <Save size={13} /> Save switchgear bays
          </Btn>
        </div>
      )}
    </div>
  )
}
