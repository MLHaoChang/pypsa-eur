// The harmonic filter design under the scan (DC review 08 PR3): what the engine sized for a failing IEEE 519 row
// or a flagged resonance. One line whenever nothing is designed (never hidden); a chosen set shows its candidates
// and, in Expert, its branches and its re-scan. An indicative best (IEEE 519 unknown, or a limit not judged) shows its rows with their
// notes only, never as chosen (W1). Screening only: the filter is a candidate, not a vendor design.
import { NOT_CALCULATED } from '../api/campusElectrical'
import type { HarmonicFilterBranch, HarmonicFilterResults, HarmonicFilterRow } from '../api/campusElectrical'
import { Tag } from '../components/PageKit'
import { VerdictChip } from '../components/gridReadiness/GridReadinessScorecard'
import { useUIStore } from '../store/uiStore'
import { TableScroll } from './CampusInvestmentSection'
import { ISLAND_SOURCE_WORDS } from './islandWords'
import {
  FILTER_FAILED, FILTER_NO_BACKGROUND, freshnessLine, kindWords, lacksBackground, notEvaluatedWords, notJudgedReasons, FILTER_OPEN_CONNECTION, passFailWords, rowNoteWords, scanVerdictWords,
} from './harmonicFilterWords'

const fig = (v: number | null | undefined, digits = 3): string =>
  v == null || !isFinite(v) ? '—' : `${Number(v.toPrecision(digits))}`

const NUM = 'text-right tabular-nums font-mono whitespace-nowrap'
const TH = 'font-normal pr-3'
const THR = 'font-normal pr-3 text-right'

/** The chosen candidate's row, or undefined: only a `chosen` verdict counts (an indicative best is not one). */
export const chosenRow = (f: HarmonicFilterResults): HarmonicFilterRow | undefined =>
  f.state === 'chosen' ? f.rows.find(r => r.verdict === 'chosen') : undefined

const verdictChip = (v: string) =>
  v === 'chosen'
    ? <span data-testid="filter-chosen-chip" className="inline-flex items-center gap-1 text-[11px] font-semibold text-text">✓ Chosen</span>
    : <VerdictChip verdict={v === 'pass' ? 'pass' : v === 'fail' || v === 'reject' ? 'fail' : 'unknown'} />

function CandidateTable({ rows, notesOnly }: { rows: HarmonicFilterRow[]; notesOnly: boolean }) {
  return (
    <TableScroll>
      <table data-testid="filter-rows" className="w-full text-[12px]">
        <thead>
          <tr className="text-left text-muted">
            {!notesOnly && <th className={TH} aria-label="Chosen"><span aria-hidden>✓</span></th>}
            <th className={TH}>Candidate</th>
            {!notesOnly && <>
              <th className={THR}>Fundamental (Mvar)</th>
              <th className={THR}>Branches</th>
              <th className={THR}>TDD before → after (%)</th>
              <th className={THR}>TDD limit (%)</th>
              <th className={TH}>Harmonic voltage</th>
              <th className={TH}>Resonance</th>
              <th className={TH}>Duty</th>
            </>}
            <th className="font-normal">{notesOnly ? 'Reading' : 'Verdict'}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            // the full table has a column per limit, so a rejected set names them in the notes-only one alone
            const note = notesOnly || r.verdict !== 'reject' ? rowNoteWords(r) : null
            return (
              <tr key={i} data-testid="filter-row" data-verdict={r.verdict} className="border-t border-border">
                {!notesOnly && <td className="py-1 pr-3 align-top">{r.verdict === 'chosen' ? <span aria-label="Chosen set">✓</span> : null}</td>}
                <td className="pr-3 align-top">
                  {kindWords(r.kind)}
                  <span className="block text-muted">{r.bus ?? '—'}{r.vn_kv != null ? ` · ${fig(r.vn_kv)}\u00A0kV` : ''}</span>
                </td>
                {!notesOnly && <>
                  <td className={`pr-3 align-top ${NUM}`}>{fig(r.q_mvar)}</td>
                  <td className={`pr-3 align-top ${NUM}`}>{r.branches ?? '—'}</td>
                  <td className={`pr-3 align-top ${NUM}`}>{fig(r.tdd_before_pct, 3)} → {fig(r.tdd_pct, 3)}</td>
                  <td className={`pr-3 align-top ${NUM}`}>{fig(r.tdd_limit_pct)}</td>
                  <td className="pr-3 align-top">{passFailWords(r.voltage_verdict)}</td>
                  <td className="pr-3 align-top">{passFailWords(r.resonance_verdict)}</td>
                  <td className="pr-3 align-top">{passFailWords(r.duty_verdict)}</td>
                </>}
                <td className="align-top">
                  <span className="inline-flex flex-wrap items-center gap-1.5">
                    {notesOnly ? <VerdictChip verdict={r.verdict === 'reject' ? 'fail' : 'unknown'} /> : verdictChip(r.verdict)}
                    {r.assumed && <Tag tone="warn">{ISLAND_SOURCE_WORDS.assumed}</Tag>}
                  </span>
                  {r.spectrum === 'demo spectrum' && <span className="block text-muted">Demo spectrum</span>}
                  {note && <span data-testid="filter-row-note" className="block whitespace-normal max-w-[34ch] text-muted">{note}</span>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </TableScroll>
  )
}

function BranchTable({ branches }: { branches: HarmonicFilterBranch[] }) {
  const c2 = branches.some(b => b.c2_v_rated_kv != null)
  return (
    <TableScroll>
      <table data-testid="filter-branches" className="w-full text-[12px]">
        <thead>
          <tr className="text-left text-muted">
            <th className={TH}>Branch</th><th className={TH}>Kind</th>
            <th className={THR}>Target order (h)</th><th className={THR}>Tuning order (h)</th>
            <th className={THR}>Q factor</th><th className={THR}>Fundamental (Mvar)</th>
            <th className={THR}>C (µF)</th><th className={THR}>L (mH)</th>
            <th className={THR}>Voltage rms (× limit)</th><th className={THR}>Voltage peak (× limit)</th>
            <th className={THR}>Current rms (× limit)</th><th className={THR}>kvar (× limit)</th>
            {c2 && <th className={THR}>C2 (kV · Mvar)</th>}
            <th className="font-normal">Duty</th>
          </tr>
        </thead>
        <tbody>
          {branches.map(b => (
            <tr key={b.branch} data-testid="filter-branch" className="border-t border-border">
              <td className={`py-1 pr-3 ${NUM}`}>{b.branch}</td>
              <td className="pr-3">{kindWords(b.kind)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.target_order)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.h_n)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.quality)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.q_mvar)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.c_uf)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.l_mh)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.v_rms_ratio, 2)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.v_peak_ratio, 2)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.i_rms_ratio, 2)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(b.kvar_ratio, 2)}</td>
              {c2 && <td className={`pr-3 ${NUM}`}>{b.c2_v_rated_kv != null ? `${fig(b.c2_v_rated_kv)} · ${fig(b.c2_q_rated_mvar)}` : '—'}</td>}
              <td>{passFailWords(b.duty_verdict)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  )
}

function RescanTable({ filter, candidate }: { filter: HarmonicFilterResults; candidate: number }) {
  const rows = filter.scan.filter(s => s.candidate === candidate)
  if (!rows.length) return null
  return (
    <TableScroll>
      <table data-testid="filter-rescan" className="w-full text-[12px]">
        <thead>
          <tr className="text-left text-muted">
            <th className={TH}>Case</th><th className={TH}>Resonance</th>
            <th className={THR}>Order (h)</th><th className={THR}>Frequency (Hz)</th><th className={THR}>|Z| (Ω)</th>
            <th className={THR}>Nearest order (h)</th><th className={THR}>Margin (h)</th><th className={THR}>Clearance ± (h)</th>
            <th className="font-normal">Verdict</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((s, i) => (
            <tr key={i} data-testid="filter-rescan-row" className="border-t border-border">
              <td className="py-1 pr-3">{s.case === 'max' ? 'Maximum short circuit' : s.case === 'min' ? 'Minimum short circuit' : s.case === 'normal' ? 'Normal short circuit' : 'Short circuit case'}</td>
              <td className="pr-3">{s.kind === 'series' ? 'Series · |Z| min' : 'Parallel · |Z| peak'}</td>
              <td className={`pr-3 ${NUM}`}>{fig(s.h_r)}</td><td className={`pr-3 ${NUM}`}>{fig(s.f_hz, 4)}</td>
              <td className={`pr-3 ${NUM}`}>{fig(s.z_peak_ohm)}</td><td className={`pr-3 ${NUM}`}>{s.nearest_order}</td>
              <td className={`pr-3 ${NUM}`}>{fig(s.margin_h, 2)}</td><td className={`pr-3 ${NUM}`}>{fig(s.limit_h)}</td>
              <td>{scanVerdictWords(s.verdict)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  )
}

const mva = (v: number) => Number(v.toPrecision(4)).toLocaleString('en-GB')
const judgedAt = (lo: number, hi: number) => (mva(lo) === mva(hi) ? `, judged at ${mva(lo)}\u00A0MVA`
  : `, judged at every fault level from ${mva(lo)} to ${mva(hi)}\u00A0MVA`)

/** The state line: one sentence, in words. */
function stateLine(f: HarmonicFilterResults, chosen: HarmonicFilterRow | undefined, branches: HarmonicFilterBranch[]): string {
  const status = f.rows[0]
  if (f.error === NOT_CALCULATED) return f.error
  switch (f.state) {
    case 'chosen': {
      const orders = branches.map(b => fig(b.h_n)).join(' and ')
      return `Chosen: ${chosen?.branches ?? branches.length} ${(chosen?.branches ?? branches.length) === 1 ? 'branch' : 'branches'}, `
        + `${fig(chosen?.q_mvar)}\u00A0Mvar at ${chosen?.bus ?? 'the connection point'}, tuned to order ${orders}. `
        + `IEEE 519 TDD ${fig(chosen?.tdd_before_pct)}\u00A0% → ${fig(chosen?.tdd_pct)}\u00A0% (limit ${fig(chosen?.tdd_limit_pct)}\u00A0%)`
        + `${chosen?.sk_min_mva != null && chosen?.sk_max_mva != null ? judgedAt(chosen.sk_min_mva, chosen.sk_max_mva) : ''}.`
    }
    case 'no filter needed': return 'No filter needed: IEEE 519, the harmonic voltage limits and the resonance scan pass at every fault level.'
    case 'not evaluated': return f.open_links?.length ? FILTER_OPEN_CONNECTION : `Not evaluated: ${notEvaluatedWords(status?.note)}.`
    case 'no passing set': return 'No passing set: no candidate clears IEEE 519, the harmonic voltage limits, the resonance clearance and the capacitor duty at every fault level.'
    case 'indicative': return 'Indicative only: not a passing design. Nothing reaches the equipment schedule or the exports.'
    default: return FILTER_FAILED
  }
}

export const FILTER_NOT_COMPUTED = 'Not computed for this run: run the grid checks again to add the filter design.'

export default function CampusHarmonicFilterBlock({ filter }: { filter: HarmonicFilterResults | null | undefined }) {
  const guided = useUIStore(st => st.uiMode) === 'guided'
  const heading = <h4 className="text-[11px] font-semibold text-text">Harmonic filter design</h4>
  if (filter == null) {
    return (
      <div data-testid="filter-block" data-state="not-computed" className="border-t border-border pt-2 flex flex-col gap-1">
        {heading}
        <p data-testid="filter-line" className="text-[12px] text-muted">{FILTER_NOT_COMPUTED}</p>
      </div>
    )
  }
  const chosen = chosenRow(filter)
  const candidate = chosen?.candidate
  const picked = candidate == null ? [] : filter.branches.filter(b => b.candidate === candidate)
  const fresh = freshnessLine(filter.freshness, filter.changed, filter.reason)
  const designRows = filter.state === 'chosen' || filter.state === 'no passing set' || filter.state === 'indicative'
  const reasons = notJudgedReasons(filter.rows)
  const anyAssumed = filter.rows.some(r => r.assumed)
  const anyC2 = picked.some(b => b.c2_v_rated_kv != null)
  return (
    <div data-testid="filter-block" data-state={filter.state} className="border-t border-border pt-2 flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {heading}
        {fresh && <span data-testid="filter-freshness"><Tag tone={fresh.tone}>{fresh.chip}</Tag></span>}
      </div>
      {filter.state === 'indicative' && (
        <p data-testid="filter-indicative" role="status"
          className="rounded-md border border-border bg-panel px-2 py-1.5 text-[12px] text-warn">
          {stateLine(filter, chosen, picked)}
        </p>
      )}
      {filter.state !== 'indicative' && (
        <p data-testid="filter-line" className={`text-[12px] ${filter.state === 'error' && filter.error !== NOT_CALCULATED ? 'text-warn' : 'text-text'}`}>
          {stateLine(filter, chosen, picked)}
        </p>
      )}
      {!!chosen?.hours_left_out && (
        <p data-testid="filter-hours-left-out" className="text-[11px] text-muted">
          The reactive balance with this filter leaves out {chosen.hours_left_out} of {chosen.hours_sized} studied hours: the load flow found no solution there.
        </p>
      )}
      {lacksBackground(filter.rows) && (
        <p data-testid="filter-no-background" className="text-[12px] text-text">{FILTER_NO_BACKGROUND}</p>
      )}
      {reasons.length > 0 && (
        <div data-testid="filter-not-judged" className="text-[12px] text-text">
          <p id="filter-not-judged-title" className="font-semibold">Still open:</p>
          <ul aria-labelledby="filter-not-judged-title" className="list-disc pl-4">
            {reasons.map(r => <li key={r}>{r}</li>)}
          </ul>
        </div>
      )}
      {fresh && <p data-testid="filter-freshness-line" className="text-[11px] text-muted">{fresh.text}</p>}
      {designRows && filter.rows.length > 0 && (
        <>
          <CandidateTable rows={filter.rows} notesOnly={filter.state === 'indicative'} />
          <p data-testid="filter-key" className="text-[11px] text-muted">
            {filter.state !== 'indicative' && <>✓ Chosen set: the smallest candidate that passes. </>}
            {anyAssumed && <>{ISLAND_SOURCE_WORDS.assumed}: a screening assumption (a demo harmonic spectrum or an assumed rating), not a measured or vendor figure. </>}
            {filter.state === 'indicative' && <>Reading: what is known of each set. None is a passing design.</>}
          </p>
        </>
      )}
      {!guided && chosen && picked.length > 0 && (
        <>
          <h5 className="text-[11px] font-semibold text-text">Branches of the chosen set</h5>
          <BranchTable branches={picked} />
          {anyC2 && (
            <p data-testid="filter-c2-note" className="text-[11px] text-muted">
              C2 rating sized by the screen ({ISLAND_SOURCE_WORDS.assumed.toLowerCase()}): the C2 the vendor must meet, not a verified C2.
            </p>
          )}
          {candidate != null && (
            <>
              <h5 className="text-[11px] font-semibold text-text">Scan with the chosen set in place</h5>
              <RescanTable filter={filter} candidate={candidate} />
            </>
          )}
          {filter.record_sha256 && (
            <p data-testid="filter-record" className="text-[11px] text-muted">
              Record <span className="font-mono">{filter.record_sha256.slice(0, 12)}</span>
            </p>
          )}
        </>
      )}
    </div>
  )
}
