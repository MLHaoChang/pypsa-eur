import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { assumedRangesApi, type RangeEnd } from '../../api/assumedRanges'
import { AssumedChip } from '../../components/AssumedChip'
import type { FS } from './cardKit'

/** The choice as its list names it; a test on the server holds each class's label to this form of its key. */
export function rangeName(choice: string): string {
  if (choice === 'own') return 'My own good and bad case'
  if (choice === 'buried_cable') return 'Buried cable, 11 to 33 kV'
  const words = choice.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

const HOURS_PER_YEAR = 8760
const LINE = 'col-span-2 -mt-0.5 text-[9px]'

function typed(fs: FS, key: string): number | null {
  const raw = (fs[key] ?? '').trim()
  const n = Number(raw)
  return raw === '' || !Number.isFinite(n) ? null : n
}

const shown = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: v >= 100 ? 0 : v < 1 ? 3 : 2 })

/** Calculated from a length: three digits, as "To check" writes them. */
const calculated = (v: number) => v.toLocaleString(undefined, { maximumSignificantDigits: 3 })

function CaseLine({ name, end, digits = shown }: { name: 'Good' | 'Bad'; end: RangeEnd; digits?: (v: number) => string }) {
  return (
    <div className={`${LINE} text-text`} data-testid={`assumed-range-${name.toLowerCase()}`}>
      {name} case: {digits(end.failures_per_year)} failures a year, {digits(end.repair_hours)} h to repair each{' '}
      <span className="text-muted"><AssumedChip source={end.source} /></span>
    </div>
  )
}

/** What is wrong with the user's own good and bad case, as the server says it; null when nothing is. The bad case is out
 *  for at least as many hours a year and at least as long each time; fewer failures alone make a case no better. */
export function ownCaseProblem(fs: FS): string | null {
  const [gf, gh, bf, bh] = ['failures_per_year_good', 'repair_hours_good', 'failures_per_year_bad', 'repair_hours_bad']
    .map(k => typed(fs, k))
  if (gf === null || gh === null) return 'Enter failures a year and hours to repair for the good case.'
  if ((bf === null) !== (bh === null)) return 'The bad case needs both failures a year and hours to repair.'
  for (const [f, h] of [[gf, gh], [bf, bh]]) {
    if (f !== null && h !== null && f * h >= HOURS_PER_YEAR) {
      return `${shown(f)} failures a year of ${shown(h)} h each leave no hour of the year running.`
    }
  }
  if (bf !== null && bh !== null && (bf * bh < gf * gh || bh < gh)) {
    return 'The bad case has to be at least as bad as the good case: at least as many hours out a year (failures × hours), and repairs at least as long.'
  }
  return null
}

/** `kv`: the voltage at the link's ends, null where it is not known; `pair`: its loads have another cable. What the studies assume for an asset without a forced-outage rate, under its "Without failure data, assume" choice. */
export function AssumedRangeNote({ fs, kv = null, pair = false }: { fs: FS; kv?: number | null; pair?: boolean }) {
  const choice = (fs.outage_range ?? '').trim()
  const typedHours = typed(fs, 'replacement_hours')
  const hours = typedHours !== null && typedHours > 0 ? typedHours : null
  const typedKm = typed(fs, 'cable_length_km')
  const km = typedKm !== null && typedKm > 0 ? typedKm : null
  const { data } = useQuery({
    queryKey: ['assumedRanges', hours, km], queryFn: () => assumedRangesApi.classes(hours, km),
    enabled: choice !== '' && choice !== 'own', staleTime: Infinity, gcTime: Infinity, placeholderData: keepPreviousData,
  })
  if ((fs.outage_rate_value ?? '').trim() !== '') {
    return choice === '' ? null
      : <div className={`${LINE} text-muted`} data-testid="assumed-range-unused">Not used while a forced-outage rate is set.</div>
  }
  if (choice === '') {
    return (
      <div className={`${LINE} text-muted`} data-testid="assumed-range-none">
        Counted as never failing, unless the library has a value for its carrier.
      </div>
    )
  }
  if (choice === 'own') {
    const problem = ownCaseProblem(fs)
    return problem
      ? <div className={`${LINE} text-warn`} role="note" data-testid="assumed-range-problem">{problem}</div>
      : <div className={LINE} data-testid="assumed-range-own"><AssumedChip source="Your values" /></div>
  }
  const picked = data?.find(c => c.key === choice)
  if (!picked) return null
  const noHours = picked.asks_replacement_hours && hours === null
  const digits = picked.asks_cable_length ? calculated : shown
  const badLength = picked.asks_cable_length && typedKm !== null && typedKm < 0
  return (
    <>
      {picked.asks_cable_length && kv !== null && (kv < 10 || kv > 36) && (
        <div className={`${LINE} text-warn`} role="note" data-testid="assumed-range-voltage">
          This link is at {shown(kv)} kV. The figures are for cables of 11 to 33 kV.
        </div>
      )}
      {picked.asks_cable_length && pair && (
        <div className={`${LINE} text-muted`} role="note" data-testid="assumed-range-pair">
          Two cables in one trench or on one board can fail together. Say below whether yours do.
        </div>
      )}
      {noHours && (
        <div className={`${LINE} text-warn`} role="note" data-testid="assumed-range-hours-missing">
          Enter the hours until the transformer is replaced. The reliability studies cannot run without them.
        </div>
      )}
      {!noHours && !badLength && picked.good && <CaseLine name="Good" end={picked.good} digits={digits} />}
      {!noHours && !badLength && picked.bad && <CaseLine name="Bad" end={picked.bad} digits={digits} />}
      {picked.good && !picked.bad && (
        <div className={`${LINE} text-muted`} data-testid="assumed-range-bad">
          No bad case: no failures in operation are published. A goal that depends on this machine stays undecided.
        </div>
      )}
      {picked.note && <div className={`${LINE} text-muted`} data-testid="assumed-range-note">{picked.note}</div>}
    </>
  )
}

/** Under the length of a cable: what is wrong with it, or what stands in for it. */
export function CableLengthNote({ fs }: { fs: FS }) {
  const km = typed(fs, 'cable_length_km')
  if (km !== null && km > 0) return null
  return km !== null && km < 0 ? (
    <div className={`${LINE} text-warn`} role="note" data-testid="assumed-range-length-wrong">
      The length of the cable has to be above 0 km.
    </div>
  ) : (
    <div className={`${LINE} text-warn`} role="note" data-testid="assumed-range-length-missing">
      Not stated: the good case assumes 1 km, the bad case 44 hours out of service a year.
    </div>
  )
}
