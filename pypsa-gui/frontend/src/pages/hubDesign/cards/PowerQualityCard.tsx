/**
 * DC chain 46b: "Power quality at the connection". The data-centre load's harmonic, current-distortion and
 * flicker emissions judged at the point of connection against the study basis (GET .../study-chain/power-quality).
 * Guided shows the verdict and the worst limit; Expert adds the limit table with margins and sources, the
 * emission table, the flicker intervals and the data gaps. Both read the one query, so they always agree.
 * Read only: nothing here writes, and stale load windows are pointed at Load smoothing, never regenerated.
 */
import { useQuery } from '@tanstack/react-query'
import { powerQualityApi, powerQualityKey, type PowerQualityCheck, type PqLimitRow } from '../../../api/studyChain'
import { errorKind } from '../../../api/profiles'
import { PageSection } from '../../../components/PageKit'
import ResultState from '../../../components/ResultState'
import { VerdictChip } from '../../../components/gridReadiness/GridReadinessScorecard'
import { useUIStore } from '../../../store/uiStore'

export const PQ_TITLE = 'Power quality at the connection'
export const PQ_HEADLINE: Record<PowerQualityCheck['verdict'], string> = {
  pass: 'Every limit is met at the connection point.',
  fail: 'At least one limit is exceeded at the connection point.',
  incomplete: 'Incomplete: some limits cannot be judged until the missing inputs below are supplied.',
}
export const PQ_WINDOWS_WORDS: Record<'stale' | 'none', string> = {
  stale: 'Flicker is not judged: the sub-second load profile is out of date. Generate it again under Load smoothing.',
  none: 'Flicker is not judged: no sub-second load profile yet. Generate it under Load smoothing.',
}
const NOT_OPEN = 'Open the project to check its power quality.'
const UNAVAILABLE = 'The power-quality check cannot be read just now.'

export function usePowerQuality(project: string | null | undefined) {
  return useQuery<PowerQualityCheck>({
    queryKey: powerQualityKey(project ?? ''),
    queryFn: () => powerQualityApi.get(project as string),
    enabled: !!project, retry: false,
  })
}

const fmt = (v: number | null | undefined) => (v == null || !Number.isFinite(v) ? '—' : Number(v.toPrecision(3)).toString())

/** The margin as a share of the limit, signed: negative when the limit is exceeded. */
export function marginPct(row: Pick<PqLimitRow, 'margin' | 'limit'>): string {
  if (row.margin == null || row.limit == null || row.limit === 0) return '—'
  const pct = (row.margin / row.limit) * 100
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(0)} %`
}

const chipVerdict = (v: PowerQualityCheck['verdict'] | PqLimitRow['verdict']) =>
  v === 'incomplete' ? 'unknown' : v

function Summary({ d }: { d: PowerQualityCheck }) {
  const w = d.worst
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <span data-testid="pq-verdict" data-verdict={d.verdict}><VerdictChip verdict={chipVerdict(d.verdict)} /></span>
        <span className="text-text">{PQ_HEADLINE[d.verdict]}</span>
        {d.qualifier && (
          <span data-testid="pq-qualifier"
            className="rounded-md border border-border px-1.5 py-0.5 text-[10.5px] text-muted">{d.qualifier}</span>
        )}
      </div>
      {w && (
        <p data-testid="pq-worst" className="text-muted">
          Worst limit: <span className="text-text">{w.label}</span>, {fmt(w.value)} against {fmt(w.limit)} {w.unit}
          {' '}(margin {marginPct(w)}).
        </p>
      )}
      {d.windows_state !== 'current' && (
        <p data-testid="pq-windows" className="text-muted">{PQ_WINDOWS_WORDS[d.windows_state]}</p>
      )}
    </div>
  )
}

function Gaps({ d, open }: { d: PowerQualityCheck, open: boolean }) {
  if (!d.data_gaps.length) return null
  return (
    <details data-testid="pq-gaps" open={open}>
      <summary className="cursor-pointer text-muted">
        {d.data_gaps.length} data {d.data_gaps.length === 1 ? 'gap' : 'gaps'}
      </summary>
      <ul className="mt-1 flex flex-col gap-0.5 pl-3">
        {d.data_gaps.map(g => (
          <li key={g.key} className="text-muted"><span className="text-text">{g.label}</span>: {g.why}</li>
        ))}
      </ul>
    </details>
  )
}

const TH = 'px-1.5 py-1 text-left font-medium text-muted'
const TD = 'px-1.5 py-1 align-top'

function LimitTable({ rows }: { rows: PqLimitRow[] }) {
  return (
    <table data-testid="pq-limits" className="w-full border-collapse text-[11px]">
      <caption className="pb-1 text-left font-medium text-text">Limits at the connection point</caption>
      <thead><tr className="border-b border-border">
        <th className={TH}>Limit</th><th className={TH}>Value</th><th className={TH}>Limit</th>
        <th className={TH}>Margin</th><th className={TH}>Verdict</th><th className={TH}>Source</th>
      </tr></thead>
      <tbody>
        {rows.map(r => (
          <tr key={r.id} data-testid={`pq-row-${r.id}`} className="border-b border-border/60">
            <td className={TD}>{r.label}</td>
            <td className={TD}>{fmt(r.value)} {r.unit}</td>
            <td className={TD}>{fmt(r.limit)} {r.unit}</td>
            <td className={TD}>{marginPct(r)}</td>
            <td className={TD}><VerdictChip verdict={chipVerdict(r.verdict)} /></td>
            <td className={`${TD} text-muted`}>{r.source}{r.note ? `; ${r.note}` : ''}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function EmissionTable({ d }: { d: PowerQualityCheck }) {
  return (
    <table data-testid="pq-emissions" className="w-full border-collapse text-[11px]">
      <caption className="pb-1 text-left font-medium text-text">Emission set of the data-centre load</caption>
      <thead><tr className="border-b border-border">
        <th className={TH}>Stage</th><th className={TH}>Rated MVA</th><th className={TH}>Spectrum</th>
        <th className={TH}>Current THD</th><th className={TH}>Source</th>
      </tr></thead>
      <tbody>
        {d.emissions.map(e => (
          <tr key={e.unit} className="border-b border-border/60">
            <td className={TD}>{e.label}</td>
            <td className={TD}>{fmt(e.rated_mva)}</td>
            <td className={TD}>{e.spectrum_source ?? e.harmonic_source ?? '—'}</td>
            <td className={TD}>{e.thd_pct == null ? '—' : `${fmt(e.thd_pct)} %`}</td>
            <td className={`${TD} text-muted`}>{e.source}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function FlickerTable({ d }: { d: PowerQualityCheck }) {
  const units = d.flicker?.units ?? []
  if (!units.length) return null
  return (
    <table data-testid="pq-flicker" className="w-full border-collapse text-[11px]">
      <caption className="pb-1 text-left font-medium text-text">Flicker per 10-minute interval</caption>
      <thead><tr className="border-b border-border">
        <th className={TH}>Window</th><th className={TH}>Interval</th><th className={TH}>Largest step MW</th>
        <th className={TH}>Changes per min</th><th className={TH}>Voltage change %</th><th className={TH}>Pst</th>
      </tr></thead>
      <tbody>
        {units.map(u => (
          <tr key={u.unit} className="border-b border-border/60">
            <td className={TD}>{u.window}</td><td className={TD}>{u.interval}</td>
            <td className={TD}>{fmt(u.step_mw)}</td><td className={TD}>{fmt(u.changes_per_min)}</td>
            <td className={TD}>{fmt(u.d_pct)}</td><td className={TD}>{fmt(u.pst)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** The card. Guided: verdict, worst limit, data gaps. Expert: the same, then the tables. A project without a
 *  data-centre load has no emission set, so the card is not shown. */
export function PowerQualityBlock({ expert = false }: { expert?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const q = usePowerQuality(project)
  if (!project) return null
  const kind = q.isError ? errorKind(q.error) : null
  if (kind === 'pq_not_dc') return null
  let body
  if (q.isError) body = <ResultState state="unavailable" reason={kind === 'project_not_open' ? NOT_OPEN : UNAVAILABLE} />
  else if (!q.data) body = <p className="text-xs text-muted">Reading the power-quality check…</p>
  else {
    body = (
      <>
        <Summary d={q.data} />
        {expert && <LimitTable rows={q.data.rows} />}
        {expert && <EmissionTable d={q.data} />}
        {expert && <FlickerTable d={q.data} />}
        <Gaps d={q.data} open={expert} />
      </>
    )
  }
  return (
    <div data-testid="power-quality"
      className={`flex flex-col gap-2 text-xs${expert ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {!expert && <p className="font-medium text-text">{PQ_TITLE}</p>}
      {body}
    </div>
  )
}

/** Expert's home: its own section after Load smoothing (Campus electrical › Inputs). */
export function PowerQualitySection() {
  const project = useUIStore(s => s.currentProject)
  const q = usePowerQuality(project)
  if (!project || (q.isError && errorKind(q.error) === 'pq_not_dc')) return null
  return (
    <PageSection title={PQ_TITLE} hint="Harmonics, current distortion and flicker of the data-centre load, against the study basis">
      <PowerQualityBlock expert />
    </PageSection>
  )
}
