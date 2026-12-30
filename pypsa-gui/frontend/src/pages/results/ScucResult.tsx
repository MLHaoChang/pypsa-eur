// ── Cover the loss of a unit (DC study chain 22, PR B) ──────────────────────
// The generator-contingency SCUC result of the last solve, read from
// `/results/scuc`. Shown on Results › Summary, in both modes, only when that
// solve covered the loss of a unit: off renders nothing, and so does a solve
// in flight (no card from an earlier run).
//
// It names the losses the commitment covered, the response time, and the
// runtime of every build (one per rolling window), so the cost of the extra
// constraints is visible. The words are the reliability settings' own ("Losses to
// cover", "Response time"); the engine's name for the method is never shown.
// After an input edit the card keeps its title and shows the shared
// out-of-date words in place of the figures (rule ag), never "Not run yet".
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { scucApi, type ScucPayload, type ScucWindow } from '../../api/scuc'
import { simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'
import { openScucSettings } from '../../layout/flowNavigation'

/** Seconds in words: "0.42 s", "12.3 s", "—" when the build's solve never ended. */
export function seconds(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s)) return '—'
  return `${s < 10 ? s.toFixed(2) : s.toFixed(1)} s`
}

function windowName(w: ScucWindow): string {
  return w.window == null ? 'Full horizon' : `Window ${w.window + 1}`
}

/** The losses shown before "(N more) Show all" folds the rest. */
export const SHOWN_AT_FIRST = 5
/** Why a "—" stands in a runtime cell (#1266). */
export const UNFINISHED = '—: that window\'s solve did not finish.'
/** The runtime sentence's words when a solve did not finish: no total is shown, never a partial one. */
export const UNFINISHED_TOTAL = 'A solve did not finish, so the time to solve is not known.'

export default function ScucResult() {
  const project = useUIStore(s => s.currentProject)
  const outOfDate = useResultsOutOfDate()
  const { data: status } = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus })
  const { data, isFetching } = useQuery({
    queryKey: nk(project, 'results', 'scuc'),
    queryFn: scucApi.get,
    retry: false,
    refetchOnWindowFocus: false,
  })
  if (!data || isFetching || status?.running || !data.on) return null
  return <ScucCard payload={data} outOfDate={outOfDate || data.out_of_date === true} />
}

function Fold({ open, onToggle, closed, testId }: {
  open: boolean; onToggle: () => void; closed: string; testId: string
}) {
  return (
    <button type="button" data-testid={testId} aria-expanded={open} onClick={onToggle}
      className="self-start text-[11px] text-muted underline underline-offset-2">
      {open ? '▾ Show fewer' : `▸ ${closed}`}
    </button>
  )
}

export function ScucCard({ payload, outOfDate = false }: { payload: ScucPayload; outOfDate?: boolean }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  const [allLosses, setAllLosses] = useState(false)
  const [perWindow, setPerWindow] = useState(false)
  const losses = payload.losses ?? []
  const notCovered = payload.not_covered ?? []
  const windows = payload.windows ?? []
  const shown = allLosses ? losses : losses.slice(0, SHOWN_AT_FIRST)
  const more = losses.length - SHOWN_AT_FIRST
  const unfinished = windows.some(w => w.solve_s == null || w.build_s == null)
  return (
    <section data-testid="summary-scuc" data-state={outOfDate ? 'stale' : 'fresh'}
      className="rounded-card border border-border bg-bg-2 px-4 py-3 flex flex-col gap-2 min-w-0">
      <h3 className="text-h3 font-semibold text-muted">{payload.title}</h3>
      {outOfDate ? (
        <p className="text-[11px] text-muted" data-testid="scuc-out-of-date">{OUT_OF_DATE_TEXT}</p>
      ) : (
        <>
          {losses.length ? (<>
          <p className="text-[11px] text-muted" data-testid="scuc-lead">
            Enough units stayed online that the rest of the fleet makes up the loss of any one of these
            within {payload.response_min} min.
          </p>
            <p className="text-[11px] text-text" data-testid="scuc-losses" aria-label="Losses to cover">
              {shown.map(l => `${l.kind} ${l.name}`).join(', ')}
            </p>
          </>) : (
            <p className="text-[11px] text-muted" data-testid="scuc-no-losses">
              This network has no unit, battery or grid link whose loss needed covering.
            </p>
          )}
          {more > 0 && (
            <Fold open={allLosses} onToggle={() => setAllLosses(a => !a)}
              closed={`(${more} more) Show all`} testId="scuc-losses-more" />
          )}
          {losses.some(l => l.kind === 'One module of') && (
            <p className="text-[11px] text-muted" data-testid="scuc-modules">
              For a unit of several modules, the loss of one running module is covered, not the loss of the whole unit
              at once. Its other running modules help to make up the loss, but not in a fuel cell or turbine built as a
              link. In such a link, and in any unit with a ramp limit, the lost module counts at its full output.
              Then more stays online than needed, and the plan can cost noticeably more.
            </p>
          )}
          {notCovered.length > 0 && (
            <p className="text-[11px] text-muted" data-testid="scuc-not-covered">
              Not covered: {notCovered.slice(0, SHOWN_AT_FIRST).map(l => `${l.kind} ${l.name}`).join(', ')}
              {notCovered.length > SHOWN_AT_FIRST ? ` and ${notCovered.length - SHOWN_AT_FIRST} more` : ''}.
              The run has no on/off decision for them, or they hold no reserve.
              {notCovered.some(l => l.kind !== 'Energy store')
                ? ' To cover one as well, pick it under Losses to cover together with all the others: only the picked ones are then covered.'
                : ''}
              {notCovered.some(l => l.kind === 'Energy store') ? ' An energy store cannot be picked.' : ''}
            </p>
          )}
          <p className="text-[11px] text-muted" data-testid="scuc-runtime">
            Runtime: {seconds(payload.build_s)} to set up the cover
            {payload.solve_s == null ? '' : `, ${seconds(payload.solve_s)} to solve`}
            {windows.length > 1 ? `, over ${windows.length} windows` : ''}.
            {payload.solve_s == null ? ` ${UNFINISHED_TOTAL}` : ''}
          </p>
          {windows.length > 1 && (
            <>
              <Fold open={perWindow} onToggle={() => setPerWindow(o => !o)}
                closed="Runtime per window" testId="scuc-windows-fold" />
              {perWindow && (
                <div data-testid="scuc-windows" className="flex flex-col gap-1">
                  <table className="w-full max-w-md text-[11px]">
                    <thead>
                      <tr className="text-[9.5px] text-muted text-left">
                        <th className="font-normal">Window</th>
                        <th className="font-normal text-right">Time steps</th>
                        <th className="font-normal text-right">Constraints added</th>
                        <th className="font-normal text-right">Setting up</th>
                        <th className="font-normal text-right">Solving</th>
                      </tr>
                    </thead>
                    <tbody>
                      {windows.map((w, i) => (
                        <tr key={i} data-testid={`scuc-window-${i}`}>
                          <td className="py-0.5 pr-2 text-text">{windowName(w)}</td>
                          <td className="text-right font-mono tabular-nums">{w.snapshots}</td>
                          <td className="text-right font-mono tabular-nums">{w.rows}</td>
                          <td className="text-right font-mono tabular-nums">{seconds(w.build_s)}</td>
                          <td className="text-right font-mono tabular-nums">{seconds(w.solve_s)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {unfinished && (
                    <p className="text-[10.5px] text-muted" data-testid="scuc-unfinished">{UNFINISHED}</p>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
      {/* Expert only: the inputs live in Solver settings; Guided has no home for them (UX 41). */}
      {expert && (
        <button type="button" data-testid="scuc-open-settings" onClick={openScucSettings}
          className="self-start inline-flex items-center gap-1 text-[11px] text-link underline underline-offset-2">
          Reliability settings ›
        </button>
      )}
    </section>
  )
}
