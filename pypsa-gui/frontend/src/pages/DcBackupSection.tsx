/** The data-centre backup (DC 03): gensets, batteries or both for a grid
 *  outage. The mode is stored in `eh_template.json`; the assessment sizes the
 *  strings, proves both legs over the outage window and prices the delta
 *  against the gensets. Shown only on a project created with a `dc_load`. */
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  campusApi, errorText,
  type DcBackupAssessment, type DcBackupMode, type DcBackupProof, type GridReadinessVerdict,
} from '../api/campusElectrical'
import { resultsApi } from '../api/simulation'
import { RESERVE_SECTION, reservesApi, reserveRevenue, reservesUseDemo, revenueUnit } from '../api/reserves'
import { openBackupInputs, showResultsTab } from '../layout/flowNavigation'
import { Btn, PageSection, Tag } from '../components/PageKit'
import { StatePill } from '../components/ResultState'
import { VerdictChip } from '../components/gridReadiness/GridReadinessScorecard'
import { ARCH_FIELD, ARCH_LABEL } from './dcWords'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { money, SYMBOL } from '../utils/money'

const NBSP = ' '
export const MODE_LABEL: Record<DcBackupMode, string> = { genset: 'Gensets', bess: 'Batteries', hybrid: 'Hybrid' }
/** The backup control's own label; the create form shares it (DC 22). */
export const BACKUP_MODE_FIELD = 'Backup mode'
const CHIP: Record<DcBackupProof['verdict'], GridReadinessVerdict> = {
  pass: 'pass', fail: 'fail', not_shown: 'unknown',
}
/** The redundancy tier in words (UX: no bare "N+1"). */
const SPARE: Record<string, string> = { N: 'no spare string', 'N+1': 'one spare string', '2N': 'a full second set' }
export { money, SYMBOL }
/** Cost-line words (UX: labels from a word map, never raw keys). */
const LINE_LABEL: Record<string, string> = {
  capex_and_repurchase: 'Capex and repurchase', fom: 'Fixed O&M', fuel: 'Fuel',
  residual_value: 'Residual value (credit)', power_capex_and_repurchase: 'Power capex and repurchase',
  power_fom: 'Power fixed O&M', energy_capex_and_repurchase: 'Energy capex and repurchase',
  energy_fom: 'Energy fixed O&M', augmentation: 'Augmentation',
}
const lineLabel = (k: string) => LINE_LABEL[k] ?? k
/** Assessment input words (UX 10: sentence case, never raw keys). Every key
 *  the backend can mark assumed has one (backend parity test). */
export const INPUT_LABEL: Record<string, string> = {
  autonomy_h: 'Autonomy', ride_through_s: 'Ride-through', string_mw: 'String size',
  test_cycles_per_year: 'Test discharges', round_trip_efficiency: 'Round-trip efficiency',
  depth_of_discharge: 'Depth of discharge', calendar_fade_per_year: 'Calendar fade',
  cycle_fade_per_full_cycle: 'Fade per full cycle', augmentation_policy: 'Augmentation',
  redundancy: 'Redundancy', retention: 'Capacity kept at end of horizon',
  genset_mw: 'Genset fleet', hybrid_genset_mw: 'Gensets kept in hybrid',
  run_hours_per_year: 'Genset run hours', heat_rate: 'Heat rate', fuel_price: 'Fuel price',
  discount_rate: 'Discount rate (real)',
}
const UNIT_WORDS: [RegExp, string][] = [
  [/MWh_th\/MWh_e/, 'MWh fuel per MWh'], [/\/MWh_th/, ' per MWh fuel'], [/h\/year/, 'h a year'],
  [/full cycles\/year/, 'a year'], [/share of nameplate\/year/, 'of nameplate a year'],
  [/share of nameplate\/full cycle/, 'of nameplate per cycle'], [/^per unit$/, ''],
  [/^real, per year$/, ''],
]
const unitWords = (u?: string) => UNIT_WORDS.reduce((acc, [re, w]) => acc.replace(re, w), u ?? '').trim()
const POLICY_WORDS: Record<string, string> = {
  none: 'none', restore_to_nameplate: 'restored to nameplate yearly', fixed_years: 'in fixed years',
}
/** Shares (per unit, share of nameplate) read as percentages. */
const isShare = (u?: string) => u === 'per unit' || (u ?? '').startsWith('share of nameplate')
const inputValue = (v: unknown, unit?: string) =>
  typeof v === 'number' ? (isShare(unit) ? `${num(v * 100)}${NBSP}%` : num(v))
    : typeof v === 'string' ? (POLICY_WORDS[v] ?? v) : String(v)
/** "2030-07-07 13:00" from an ISO or "YYYY-MM-DD HH:MM:SS" timestamp (UX 10). */
const minute = (t: string) => t.slice(0, 16).replace('T', ' ')

/** A window's start; every investment period repeats the same hours, so its period is named. */
const windowStart = (first: string, period?: number | 'ALL') => {
  if (period == null || period === 'ALL') return minute(first)
  const [, month, day, time] = /^\d{4}-(\d\d)-(\d\d)[T ](\d\d:\d\d)/.exec(first) ?? []
  // The timestamps carry the base year in every period, so only the period names one.
  return month ? `${Number(day)} ${MONTHS[Number(month) - 1]} ${time} (period ${period})` : `${minute(first)} (period ${period})`
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const WINDOW_WORD: Record<DcBackupProof['verdict'], string> = { pass: 'passes', fail: 'fails', not_shown: 'not shown' }

const num = (v: number | null | undefined, digits = 3) =>
  v == null || !Number.isFinite(v) ? '–' : v.toLocaleString('en', { maximumSignificantDigits: digits })
const qty = (v: number | null | undefined, unit: string, digits = 3) => `${num(v, digits)}${NBSP}${unit}`
const plural = (n: number, one: string, many: string) => `${n}${NBSP}${n === 1 ? one : many}`

const MOST_NAMED = 5
/** Which gensets a row was tested without (E4-20); null for a row without gensets. */
function sparesOut(p?: DcBackupProof): string | null {
  if (!p?.genset_fleet_mw || !p.gensets_out || p.verdict === 'not_shown') return null
  const out = p.gensets_out.map(u => `${u.name} (${u.units > 1 ? `${u.units} units, ` : ''}${qty(u.mw, 'MW')})`)
  const more = out.length - MOST_NAMED
  const named = out.slice(0, MOST_NAMED).join(', ') + (more > 0 ? ` and ${more} more` : '')
  return `tested ${out.length ? `without ${named}` : 'with every genset'}, ${qty(p.genset_in_service_mw, 'MW')} of gensets left.`
}

/** The stored backup mode of a data-centre project, or null when it has no `dc_load`. */
function storedArch(meta: unknown): string {
  const a = (meta as { dc_load?: { spec?: { architecture?: string } } } | null)?.dc_load?.spec?.architecture ?? 'ac'
  return ARCH_LABEL[a as keyof typeof ARCH_LABEL] ?? a
}

function storedMode(meta: unknown): DcBackupMode | null {
  const dc = (meta as { dc_load?: { spec?: { backup?: { mode?: DcBackupMode } } } } | null)?.dc_load
  if (!dc?.spec) return null
  return dc.spec.backup?.mode ?? 'genset'
}

export default function DcBackupSection({ name }: { name: string }) {
  const key = nk(name, 'adequacy', 'eh_template')
  const { data: meta } = useQuery({
    queryKey: key,
    queryFn: () => resultsApi.getEhTemplate(name, { quiet: true }),
    staleTime: Infinity,
  })
  const mode = storedMode(meta)
  const [result, setResult] = useState<DcBackupAssessment | null>(null)
  const [assessError, setAssessError] = useState<string | null>(null)

  const assess = useMutation({
    mutationFn: () => campusApi.assessDcBackup(name),
    onMutate: () => { setAssessError(null) },
    onSuccess: setResult,
    onError: e => setAssessError(errorText(e)),
  })

  if (mode == null) return null
  return (
    <div data-testid="dc-backup">
      <PageSection title="Backup" hint="Gensets, batteries or both for a grid outage">
        <div className="flex items-center gap-2" data-testid="dc-backup-mode" data-mode={mode}>
          <span className="text-[12px] text-muted" data-testid="dc-backup-mode-readonly">
            {BACKUP_MODE_FIELD}: {MODE_LABEL[mode]} · {ARCH_FIELD}: {storedArch(meta)}{' '}
            <button type="button" data-testid="dc-backup-mode-open" className="text-link underline underline-offset-2"
              onClick={() => openBackupInputs('Grid study')}>Set in Assets &amp; sizing ›</button>
          </span>
          <Btn onClick={() => assess.mutate()} disabled={assess.isPending}>
            <span data-testid="dc-backup-assess">{assess.isPending ? 'Assessing…' : 'Assess'}</span>
          </Btn>
        </div>
        {assessError && <p className="mt-1 text-[12px] text-danger" data-testid="dc-backup-error">{assessError}</p>}
        {result && <Assessment result={result} stale={result.mode !== mode} stored={mode} />}
        <ReserveLine name={name} />
      </PageSection>
    </div>
  )
}

/** One line on the reserve products this backup carries (DC 06), only when
 *  the project has some (`/results/reserves` answers 200). The link opens the
 *  Results storage tab; Back returns here. */
function ReserveLine({ name }: { name: string }) {
  const { data } = useQuery({
    queryKey: nk(name, 'results', 'reserves'),
    queryFn: reservesApi.get,
    retry: false,
  })
  if (!data) return null
  const revenue = reserveRevenue(data.lines)
  return (
    <p className="mt-2 text-[12px]" data-testid="dc-backup-reserves">
      Reserve products: {data.products.length} · revenue{' '}
      {revenue == null ? <span className="text-muted">not solved</span>
        : <>{revenue < 0 ? '−' : ''}{money(revenue)} <span className="text-muted">({revenueUnit(data)})</span>
          {reservesUseDemo(data) && <> <Tag tone="warn">demo</Tag></>}</>}
      {' · '}headroom{' '}
      {data.headroom_h_per_string == null
        ? <span className="text-muted">not set</span>
        : `${num(data.headroom_h_per_string)}${NBSP}h per string`}
      {' · '}
      <button type="button" className="text-link underline underline-offset-2" data-testid="dc-backup-reserves-open"
        onClick={() => showResultsTab('storage', { section: RESERVE_SECTION, from: 'Grid study' })}>Storage view ›</button>
    </p>
  )
}

const LEG_LABEL: Record<string, string> = {
  genset: 'Gensets', hybrid_genset: 'Gensets kept', bess: 'Batteries',
}

function Assessment({ result, stale, stored }: { result: DcBackupAssessment; stale: boolean; stored: DcBackupMode | null }) {
  const guided = useUIStore(s => s.uiMode) === 'guided'
  const { window: w, sizing: s, cost: c } = result
  const crit = result.windows?.critical ?? w
  const short = result.windows?.shortfall
  const legs = (['genset', result.mode] as DcBackupMode[]).filter((m, i, a) => a.indexOf(m) === i)
  const spares = legs.flatMap(m => { const words = sparesOut(result.proofs[m]); return words ? [{ m, words }] : [] })
  const assumed = c.inputs.filter(i => i.assumed)
  return (
    <div className="mt-2 space-y-2 text-[12px]" data-testid="dc-backup-result" data-stale={stale}>
      {result.built.mode !== 'genset' && (
        <p className="text-muted" data-testid="dc-backup-built">
          This project was created with {BACKUP_MODE_FIELD} set to {MODE_LABEL[result.built.mode]}, so it is assessed as
          if created with {MODE_LABEL.genset}. {result.built.notes.join(' ')}
        </p>
      )}
      {stale && (
        <p className="flex items-center gap-2" data-testid="dc-backup-stale">
          <StatePill state="stale" />
          <span className="text-muted">This assessment is for {MODE_LABEL[result.mode]}. Assess again for {stored ? MODE_LABEL[stored] : 'the stored mode'}.</span>
        </p>
      )}
      <div className={stale ? 'opacity-50 space-y-2' : 'space-y-2'}>
        <p>
          {qty(crit.hours, 'h')} outage window from {windowStart(crit.first, crit.period)}, {qty(crit.energy_mwh, 'MWh')} critical energy.
        </p>
        {short && (
          <p data-testid="dc-backup-shortfall-window">
            Batteries&apos; window from {windowStart(short.first, short.period)}, {qty(short.energy_mwh, 'MWh')} above the firm gensets.
          </p>
        )}
        <table className="w-full text-[11px]">
          <thead className="text-muted">
            <tr><th className="text-left font-normal">Leg</th><th className="text-left font-normal">Verdict</th>
              <th className="text-right font-normal">Unserved in window, MWh</th>
              <th className="text-right font-normal">Unserved outside, MWh</th></tr>
          </thead>
          <tbody>
            {legs.map(m => {
              const p = result.proofs[m]
              if (!p) return null
              return (
                <tr key={m} data-testid={`dc-backup-proof-${m}`}>
                  <td>{MODE_LABEL[m]}</td>
                  <td>
                    <VerdictChip verdict={CHIP[p.verdict]} />
                    {p.verdict === 'not_shown' && p.reason && <span className="text-muted">: {p.reason}</span>}
                  </td>
                  <td className="text-right tabular-nums">{num(p.window_unserved_mwh)}</td>
                  <td className="text-right tabular-nums">{num(p.on_grid_unserved_mwh)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {legs.map(m => {
          const p = result.proofs[m]
          if (!p?.window || !p.other_windows?.length) return null
          return (
            <p key={m} className="text-[11px] text-muted" data-testid={`dc-backup-windows-${m}`}>
              {MODE_LABEL[m]}: the verdict is for the window from {windowStart(p.window.first, p.window.period)}. Also tried:{' '}
              {p.other_windows.map(o => o.no_critical_load ? `no critical load in ${o.period}` : `${windowStart(o.window_first, o.period)} ${WINDOW_WORD[o.verdict]}`).join('; ')}.
            </p>
          )
        })}
        {legs.map(m => {
          const p = result.proofs[m]
          if (!p?.not_tried_note || p.reason === p.not_tried_note) return null
          return <p key={m} className="text-[11px] text-muted">{MODE_LABEL[m]}: {p.not_tried_note}</p>
        })}
        <div data-testid="dc-backup-gensets-out">
          {spares.length === 2 && spares[0].words === spares[1].words
            ? <p className="text-[11px] text-muted">Both {spares[0].words}</p>
            : spares.map(({ m, words }) => <p key={m} className="text-[11px] text-muted">{MODE_LABEL[m]}: {words}</p>)}
          {[...new Set(legs.flatMap(m => result.proofs[m]?.gensets_out_notes ?? []))].map(note => (
            <p key={note} className="text-[11px] text-warn">{note}</p>
          ))}
        </div>
        {result.mode !== 'genset' && (
          <p data-testid="dc-backup-sizing">
            {plural(s.strings_n, 'string', 'strings')} of {qty(s.string_mw, 'MW')} ({SPARE[s.redundancy] ?? s.redundancy}),{' '}
            {qty(s.strings_n * s.e_usable_mwh_per_string, 'MWh')} usable; {qty(s.shortfall_mw, 'MW')} above the firm gensets.
          </p>
        )}
        <CostLine result={result} />
        {result.mode !== 'genset' && assumed.length > 0 && (
          <p className="text-[11px] text-muted" data-testid="dc-backup-assumed">
            {assumed.map((i, k) => (
              <span key={i.key}>{k > 0 && '; '}{INPUT_LABEL[i.key] ?? i.key}: {inputValue(i.value, i.unit)}{unitWords(i.unit) ? `${NBSP}${unitWords(i.unit)}` : ''}{' '}
                <span className="rounded border border-border px-1 text-[10px]">assumed</span></span>
            ))}
          </p>
        )}
        {!guided && result.mode !== 'genset' && (
          <details>
            <summary className="cursor-pointer text-muted">Cost lines</summary>
            <table className="w-full text-[11px]" data-testid="dc-backup-lines">
              <thead className="text-muted">
                <tr><th className="text-left font-normal">Leg</th><th className="text-left font-normal">Line</th>
                  <th className="text-right font-normal">NPV</th></tr>
              </thead>
              <tbody>
                {c.lines.map(l => (
                  <tr key={`${l.leg}-${l.line}`}>
                    <td>{LEG_LABEL[l.leg] ?? l.leg}</td><td>{lineLabel(l.line)}</td>
                    <td className="text-right tabular-nums">{l.npv < 0 ? '−' : ''}{money(l.npv, l.unit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        )}
        <ul className="text-[11px] text-muted list-disc pl-4">
          <li>The batteries' charge at the start of the outage assumes perfect foresight.</li>
          <li>The strings are unpriced in the solve; their cost is in this comparison only.</li>
          {result.basis && <>
            <li data-testid="dc-backup-basis">Read the network saved at {minute(result.basis.network_saved_at)} UTC.</li>
            {result.basis.not_reproduced.map(t => <li key={t}>Not reproduced from a normal solve: {t}.</li>)}
          </>}
        </ul>
      </div>
    </div>
  )
}

function CostLine({ result }: { result: DcBackupAssessment }) {
  const c = result.cost
  if (result.mode === 'genset') return null
  if (c.delta == null) {
    // The input the engine could not read, in the card's own words. No input has a GUI field that edits it
    // (the backup spec and pack prices are not in the app), so none gets a link; an unnamed one says so.
    const unread = c.inputs.find(i => i.value == null || (typeof i.value === 'number' && !Number.isFinite(i.value)))
    const word = unread ? INPUT_LABEL[unread.key] : undefined
    return (
      <p data-testid="dc-backup-cost">
        The cost against the gensets cannot be priced{word ? `. Missing: ${word}.` : ': an input is missing.'}
      </p>
    )
  }
  const amount = money(c.delta, c.currency)
  return (
    <p data-testid="dc-backup-cost">
      Cost over {plural(c.years, 'year', 'years')} vs gensets:{' '}
      <span className="font-medium">
        {c.delta > 0 ? `costs ${amount} more` : c.delta < 0 ? `saves ${amount}` : 'costs the same'}
      </span>{' '}
      (NPV, {num(c.discount_rate * 100)}{NBSP}% real{c.money_year ? `, ${c.money_year} money` : ''}).
    </p>
  )
}
