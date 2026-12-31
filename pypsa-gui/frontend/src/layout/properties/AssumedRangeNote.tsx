import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { assumedRangesApi, type RangeEnd } from '../../api/assumedRanges'
import { AssumedChip } from '../../components/AssumedChip'
import type { FS } from './cardKit'

/** The choice as its list names it; a test on the server holds each class's label to this form of its key. */
export function rangeName(choice: string): string {
  if (choice === 'own') return 'My own good and bad case'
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

const shown = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: v >= 100 ? 0 : 2 })

function CaseLine({ name, end }: { name: 'Good' | 'Bad'; end: RangeEnd }) {
  return (
    <div className={`${LINE} text-text`} data-testid={`assumed-range-${name.toLowerCase()}`}>
      {name} case: {shown(end.failures_per_year)} failures a year, {shown(end.repair_hours)} h to repair each{' '}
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

/** What the studies assume for an asset without a forced-outage rate, under its "Without failure data, assume" choice. */
export function AssumedRangeNote({ fs }: { fs: FS }) {
  const choice = (fs.outage_range ?? '').trim()
  const typedHours = typed(fs, 'replacement_hours')
  const hours = typedHours !== null && typedHours > 0 ? typedHours : null
  const { data } = useQuery({
    queryKey: ['assumedRanges', hours], queryFn: () => assumedRangesApi.classes(hours),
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
  return (
    <>
      {noHours && (
        <div className={`${LINE} text-warn`} role="note" data-testid="assumed-range-hours-missing">
          Enter the hours until the transformer is replaced. The reliability studies cannot run without them.
        </div>
      )}
      {!noHours && picked.good && <CaseLine name="Good" end={picked.good} />}
      {!noHours && picked.bad && <CaseLine name="Bad" end={picked.bad} />}
      {picked.good && !picked.bad && (
        <div className={`${LINE} text-muted`} data-testid="assumed-range-bad">
          No bad case: no failures in operation are published. A goal that depends on this machine stays undecided.
        </div>
      )}
      {picked.note && <div className={`${LINE} text-muted`} data-testid="assumed-range-note">{picked.note}</div>}
    </>
  )
}
