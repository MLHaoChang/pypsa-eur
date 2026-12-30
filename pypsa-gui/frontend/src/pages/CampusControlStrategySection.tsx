// The grid-connected control proposal (DC 12 slice 12c), above the island's
// grid-forming settings in the Grid-forming tab.
//
// Thin like CampusIslandGfmSection:
// - the proposal is READ from `GET …/island/control-strategy` with its state
//   (not run, out of date, unknown, incomplete, ready); a non-ready state is one
//   sentence naming the precondition or the next action (UX (aa), (ag));
// - Guided says, per converter, one plain-word line built by `controlStrategyWords`
//   (shared with the asset form's Controls block), the connection point's line and
//   the fixed screening line. Expert shows the same lines, then the full table,
//   the ledger and the EMT/RMS line: Expert never shows less than Guided;
// - the proposal is applied through the edit card: the write carries the card's
//   digest, the receipt reads the values back, and a "Re-solve the hub" line with
//   Solve follows when the hub's island rows read them. Nothing jumps on its own.
import ResultState from '../components/ResultState'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Play, X } from 'lucide-react'
import { campusApi, errorText, isOtherKind, type ControlStrategyRow, type ControlStrategyState } from '../api/campusElectrical'
import type { ShownPart } from '../api/displayedResults'
import { errorKind } from '../api/memory'
import type { FlowSectionId } from '../api/flow'
import { Btn } from '../components/PageKit'
import { EditCardTable, EditReceiptLine, type EditCard, type EditCardRow, type EditReceipt } from '../components/EditCard'
import { openFlowTarget, openFlowTargetInPlace, showGridReadinessFrom, showResultsTab, withReturnFrom } from '../layout/flowNavigation'
import { useUIStore } from '../store/uiStore'
import { controlModeLabel } from '../plainNames'
import { ISLAND_REPORT_KEY } from './CampusIslandSection'
import {
  BAND_WORDS, CONTROL_STRATEGY_KEY, READINESS_LIST, SCREENING_LINE, SCREENING_LINE_EXPERT, controlStrategyStateWords, appliedWords, lossWords, GO_BACK, inUseFailsWords,
  UNREADABLE_KIND, UNREADABLE_WORDS, controlStrategyWords, cutOffWords, guidedAction, modeWords, noteLines, pocWords, qModeWords,
} from './controlStrategyWords'

/** The tab the unit links leave from: the Back pill names it. */
export const CONTROL_STRATEGY_ORIGIN = 'Grid-forming'
/** The apply's refusal of a card made before the values changed (`edit_preview_stale`). */
export const PREVIEW_STALE = 'The values changed since you reviewed them. Review again.'
const STATE_KEY = (name: string) => ['campusElectrical', 'state', name] as const   // CAMPUS_KEY (the panel's import graph reaches this file)

const TH = 'text-left font-medium px-2'
const TD = 'px-2'
const FIG = 'px-2 text-right font-mono'
const num = (v: number | null | undefined) =>
  v === null || v === undefined ? 'not stated' : v.toLocaleString('en-US', { maximumSignificantDigits: 3 })
const range = (r: [number, number] | null) =>
  !r ? '—' : r[0] === r[1] ? num(r[0]) : `${num(r[0])}–${num(r[1])}`

/** A control-mode row in the Controls block's words, which Guided shows instead of the engine's
 *  keys; the card's digest is unchanged, as the rows are only displayed. */
const modeLabel = (v: EditCardRow['old']) => (typeof v === 'string' ? controlModeLabel(v) : v)
/** Q(V) points as pairs in both modes, "(0.9, 0.33) (0.97, 0)": as one string they run together, and would
 *  not wrap in Guided's narrow column. */
const pairs = <T,>(v: T): T | string =>
  Array.isArray(v) ? v.map(p => `(${Array.isArray(p) ? p.join(', ') : p})`).join(' ') : v
const wordedRow = (r: EditCardRow): EditCardRow =>
  r.field === 'control' && !r.words ? { ...r, words: { old: modeLabel(r.old), new: modeLabel(r.new) } }
    : r.field === 'qu_points' ? { ...r, old: pairs(r.old), new: pairs(r.new), readback: pairs(r.readback) } : r
const worded = <T extends { rows: EditCardRow[] }>(c: T): T => ({ ...c, rows: c.rows.map(wordedRow) })

/** The card's notes with the action named as Guided's button names it. */
const guidedNotes = (c: EditCard): EditCard =>
  ({ ...c, rows: c.rows.map(r => (r.role === 'note' && r.note ? { ...r, note: guidedAction(r.note) } : r)) })

/** Open the unit's properties, mode-aware, with Back naming where the section sits (`back`). */
function openUnit(component: string, entity: string, back: string) {
  const target = { section: 'assets' as FlowSectionId, panel: null, component, entity, field: null }
  const open = useUIStore.getState().uiMode === 'guided' ? openFlowTargetInPlace : openFlowTarget
  withReturnFrom(() => open(target), back)
}

/** The unit's name: one link to its properties when the server names its project element, else plain text. */
function UnitName({ row, back }: { row: ControlStrategyRow; back: string }) {
  if (!row.pypsa_name || !row.component) return <span data-testid={`cs-unit-${row.unit}`}>{row.unit}</span>
  const { pypsa_name: name, component } = row
  return (
    <button type="button" data-testid={`cs-unit-${row.unit}`} onClick={() => openUnit(component, name, back)}
      className="text-link underline underline-offset-2">{row.unit}</button>
  )
}

/** `words` with the name of the grid readiness list as its link. */
function ReadinessLinked({ words, back }: { words: string; back: string }) {
  const [before, after] = words.split(READINESS_LIST)
  return <>{before}<button type="button" data-testid="cs-readiness" onClick={() => showGridReadinessFrom(back)}
    className="text-link underline underline-offset-2">{READINESS_LIST}</button>{after}</>
}

/** `backLabel` names the place a unit link's Back returns to: the Grid-forming tab, or Guided's
 *  Control chapter. */
export default function CampusControlStrategySection(
  { name, backLabel = CONTROL_STRATEGY_ORIGIN, shown }: {
    name: string; backLabel?: string
    /** The Grid-forming tab's bound proposal (A5.2 S6c), rendered in place of this section's own read. */
    shown?: ShownPart<ControlStrategyState>
  },
) {
  const qc = useQueryClient()
  const guided = useUIStore(s => s.uiMode) === 'guided'
  const requestRunSolve = useUIStore(s => s.requestRunSolve)
  const prop = useQuery({ queryKey: CONTROL_STRATEGY_KEY(name), queryFn: () => campusApi.controlStrategy(name), retry: false,
    // the Control chapter shows this section for a refused read: a retry here would hide it again, in a loop
    retryOnMount: false, enabled: !shown })
  const [refusal, setRefusal] = useState<string | null>(null)
  const [card, setCard] = useState<EditCard | null>(null)
  const [receipt, setReceipt] = useState<EditReceipt | null>(null)
  const [applied, setApplied] = useState<{ changes: number; hubResolveNeeded: boolean } | null>(null)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: CONTROL_STRATEGY_KEY(name) })
    qc.invalidateQueries({ queryKey: ['campusElectrical', 'island', name] })
    qc.invalidateQueries({ queryKey: ['campusElectrical', 'gfmSettings', name] })
    qc.invalidateQueries({ queryKey: STATE_KEY(name) })
    qc.invalidateQueries({ queryKey: ISLAND_REPORT_KEY(name) })
  }
  const review = useMutation({
    mutationFn: () => campusApi.controlStrategyCard(name),
    onMutate: () => { setRefusal(null); setReceipt(null); setApplied(null) },
    onSuccess: c => setCard(worded(c)),
    onError: e => setRefusal(errorText(e)),
  })
  const apply = useMutation({
    mutationFn: (digest: string) => campusApi.applyControlStrategy(name, digest),
    onMutate: () => setRefusal(null),
    onSuccess: out => {
      setCard(null); setReceipt(out.receipt ? worded(out.receipt) : null)
      setApplied({ changes: out.changes.length, hubResolveNeeded: out.hub_resolve_needed })
      refresh()
    },
    onError: e => {
      // A busy project (409: a job runs) keeps the card to apply once it ends; a card made before
      // the values changed is gone and must be reviewed again.
      const stale = errorKind(e) === 'edit_preview_stale'
      if (stale || !isOtherKind(e)) setCard(null)
      setRefusal(stale ? PREVIEW_STALE : errorText(e))
      refresh()
    },
  })

  const data = shown ? shown.data ?? undefined : prop.data
  const stateLine = data ? controlStrategyStateWords(data, guided) : null
  const ready = data?.state === 'ready'
  const poc = ready ? pocWords(data.poc, data.reachable) : null
  const cutOff = ready ? cutOffWords(data.cut_off) : null
  const fails = data?.loss?.verdict === 'fails'
  // a known fail of the settings in use never waits behind the Review button
  const inUseFails = !fails && data?.loss?.current.verdict === 'fails' ? inUseFailsWords(data.loss.current.cause) : null
  const islandLink = (
    <button type="button" data-testid="cs-island" className="text-link underline underline-offset-2"
      onClick={() => showResultsTab('island', { from: backLabel })}>Open the island results</button>
  )

  return (
    <div className="mt-2" data-testid="cs-section">
      <h3 className="text-[13px] font-semibold mb-1">Grid-connected control</h3>
      {prop.isError && <p className="text-[12px] text-danger" data-testid="cs-error">{
        errorKind(prop.error) !== UNREADABLE_KIND ? errorText(prop.error) : guided ? guidedAction(UNREADABLE_WORDS) : UNREADABLE_WORDS}</p>}
      {!shown && prop.isPending && <p className="text-[12px] text-muted">Loading…</p>}
      {shown?.state === 'unreadable' && (
        <div data-testid="cs-unreadable"><ResultState state="read_failed" reason="The control strategy could not be read. Try again in a moment." /></div>
      )}
      {stateLine && <p className={`text-[12px] mb-1 ${data?.cause === 'failed' ? 'text-warn' : 'text-muted'}`} data-testid="cs-state">{data?.cause === 'failed' ? <ReadinessLinked words={stateLine} back={backLabel} /> : stateLine}</p>}
      {ready && data.rows.length === 0 && (
        <p className="text-[12px] text-muted mb-1" data-testid="cs-state">
          Nothing to propose: the campus file has no converter.
        </p>
      )}
      {ready && data.rows.length > 0 && (
        <div data-testid="cs-proposal">
          <ul className="text-[12px] space-y-0.5" data-testid="cs-lines">
            {data.rows.map(r => (
              <li key={r.unit} data-testid={`cs-line-${r.unit}`}>
                <UnitName row={r} back={backLabel} />: <span data-testid={`cs-words-${r.unit}`}>{controlStrategyWords(r, data.escr_eff)}</span>
              </li>
            ))}
          </ul>
          {poc && <p className="text-[12px] mt-1" data-testid="cs-poc">{poc}</p>}
          {/* one screening line per mode: Expert's names the study kind (UX (48)) */}
          {guided
            ? <p className="text-[11.5px] text-muted mt-1" data-testid="cs-screening">{SCREENING_LINE}</p>
            : <p className="text-[11.5px] text-muted mt-1" data-testid="cs-screening-expert">{SCREENING_LINE_EXPERT}</p>}
          {cutOff && <p className="text-[11.5px] text-muted mt-1" data-testid="cs-cut-off">
            {cutOff}{' '}
            {inUseFails && <><span className="text-warn" data-testid="cs-in-use-fails">{inUseFails}</span> {islandLink} </>}
            <span className={fails ? 'text-warn' : ''} data-testid="cs-loss">{lossWords(data.loss, guided)}</span>
            {(fails || data.loss?.cause === 'gaps') && <> {islandLink}</>}
          </p>}
          {data.applied && (
            <div className="mt-2" data-testid="cs-applied">
              <p className="text-[12px] text-warn mb-1">{appliedWords(data.applied)}</p>
              <EditCardTable guided={guided} labels={{ header: '', caption: 'Values from before the apply', old: 'Before', new: 'In use now' }}
                card={worded({ version: 1, kind: 'settings_edit', tool: 'campus_control_strategy', rows: data.applied.rows,
                  says: '', complete: true, digest: '' })} />
              <p className="text-[11.5px]" data-testid="cs-go-back">{guided ? guidedAction(GO_BACK) : GO_BACK}</p>
            </div>
          )}
          {!guided && <ExpertDetail rows={data.rows} ledger={data.ledger} />}
        </div>
      )}
      {refusal && <p className="text-[12px] text-danger mt-2" data-testid="cs-refusal">{refusal}</p>}
      {ready && data.rows.length > 0 && !card && (
        <div className="mt-2">
          <Btn onClick={() => review.mutate()} disabled={review.isPending} data-testid="cs-review">
            <Check size={13} /> Review the changes to apply
          </Btn>
        </div>
      )}
      {card && (
        <div className="mt-2 space-y-2" data-testid="cs-card">
          <EditCardTable card={guided ? guidedNotes(card) : card} guided={guided} />
          <div className="flex gap-2">
            <Btn onClick={() => apply.mutate(card.digest)} disabled={apply.isPending} data-testid="cs-apply">
              <Check size={13} /> Apply to the island data and the campus file
            </Btn>
            <Btn onClick={() => setCard(null)} disabled={apply.isPending}><X size={13} /> Cancel</Btn>
          </div>
        </div>
      )}
      {receipt && <EditReceiptLine receipt={receipt} disabled onRequest={() => undefined} guided={guided} />}
      {applied && (
        <p className="text-[12px] mt-2" data-testid="cs-resolve" role="status">
          {applied.changes === 0
            ? 'Nothing changed: the controls already match the proposal.'
            : <>Applied ({applied.changes} setting{applied.changes === 1 ? '' : 's'}).{' '}
                {applied.hubResolveNeeded
                  ? <>Re-solve the hub: these controls change its island rows.{' '}
                      <Btn onClick={requestRunSolve}><Play size={12} /> Solve</Btn></>
                  : 'Island constraints are off, so the hub solve does not read these controls.'}</>}
        </p>
      )}
    </div>
  )
}

/** Expert's detail under the shared lines: every column, each unit's notes and sources, and the ledger.
 *  The table keeps every cell on one line; the long notes and sources sit under it (UX (48)). */
function ExpertDetail({ rows, ledger }: { rows: ControlStrategyRow[]; ledger: string[] }) {
  return (
    <div className="mt-2" data-testid="cs-expert">
      <div className="overflow-x-auto">
        <table className="text-[12px] whitespace-nowrap" data-testid="cs-table">
          <thead><tr>
            {['unit', 'bus'].map(h => <th key={h} className={TH}>{h}</th>)}
            <th className={`${TH} text-right`}>ESCR</th>
            {['band', 'near edge', 'mode', 'Q mode'].map(h => <th key={h} className={TH}>{h}</th>)}
            {['Q droop %', 'droop range %', 'H range s', 'current limit pu'].map(h => <th key={h} className={`${TH} text-right`}>{h}</th>)}
          </tr></thead>
          <tbody>
            {rows.map(r => (
              <tr key={r.unit}>
                <td className={TD}>{r.unit}</td>
                <td className={TD}>{r.bus}</td>
                <td className={FIG}>{num(r.escr_worst)}</td>
                <td className={TD}>{BAND_WORDS[r.band] ?? r.band.replace(/_/g, ' ')}</td>
                <td className={TD}>{r.near_edge ? 'yes' : 'no'}</td>
                <td className={TD}>{modeWords(r.mode)}</td>
                <td className={TD}>{r.q_mode ? qModeWords(r.q_mode) : '—'}</td>
                <td className={FIG}>{r.q_droop_pct === null ? '—' : num(r.q_droop_pct)}</td>
                <td className={FIG}>{range(r.gfm_droop_pct_range)}</td>
                <td className={FIG}>{range(r.h_s_range)}</td>
                <td className={FIG}>{r.i_max_pu === null ? '—' : num(r.i_max_pu)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-muted mt-1" data-testid="cs-dash-key">
        A dash: the setting does not apply to the unit's mode.
      </p>
      <ul className="text-[11.5px] mt-2 space-y-1" data-testid="cs-notes">
        {rows.map(r => (
          <li key={r.unit} data-testid={`cs-notes-${r.unit}`}>
            <span className="font-medium">{r.unit}</span>
            <ul className="list-disc ml-5 text-muted">
              {/* the engine's notes in words, one per line (UX (48)) */}
              {noteLines(r.note).map(n => <li key={n}>{n}</li>)}
              {/* the rules sit here, not in a table column, so the table fits the panel (UX (48)) */}
              {r.rules.length > 0 && <li>Rules: {r.rules.join(', ')}</li>}
              {r.sources.length > 0 && <li>Sources: {r.sources.join(' · ')}</li>}
            </ul>
          </li>
        ))}
      </ul>
      <details className="mt-2 text-[11.5px] text-muted">
        <summary>What the screen assumed</summary>
        <ul className="list-disc ml-5" data-testid="cs-ledger">
          {ledger.map(l => <li key={l}>{l}</li>)}
        </ul>
      </details>
    </div>
  )
}
