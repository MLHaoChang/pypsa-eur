// The investment case's run line, the same in Guided's Investment tile and
// Expert's Investment case (template-e2e issue 22, slice S2; GK B3 F1, F3):
// what it compares before a run, "Running…" during one, what it compared after,
// and an ordered checklist of the inputs it needs when it is refused.
import type { InvestmentCaseReportPayload } from '../../../api/types'
import { useUIStore } from '../../../store/uiStore'
import { useProjectRunLabel } from '../NotSolved'
import { openSiteConnection } from '../../economics/SiteConnectionLink'
import { openPanel } from '../openPanel'
import {
  beforeRunText, comparedLine, couldNotFinish, NEED_ORDER, NEED_TEXT, NEEDS_LEAD, RUNNING, type Need,
} from './investmentCaseNeeds'
import type { InvestmentCaseRun } from './useInvestmentCaseRun'
import { useNoLoadPlant } from '../../../hooks/useVerdictStudyEntry'

const OPEN: Record<Need, () => void> = {
  // The project's one run (C#04, C#19, DC-STUDY-RUN-1): the study in Guided with one, which the case
  // then reads; otherwise the dispatch solve, never the study again in Expert.
  solve: () => useUIStore.getState().requestProjectRun(),
  connection: openSiteConnection,
  cod: () => openPanel('commercial', 'economics'),
  finance: () => openPanel('commercial', 'economics'),
}

/** The server's busy sentence as a sentence ("a frontier study is running — wait for it to finish"). */
const sentence = (t: string) => {
  const s = t.trim()
  return `${s.charAt(0).toUpperCase()}${s.slice(1)}${/[.!?]$/.test(s) ? '' : '.'}`
}

/** Where a need's link goes: the solve is an action, named for the run it starts (UX plan GO, point 2);
 *  the others open a panel (›). */
const linkLabel = (need: Need, runLabel: string) => (need === 'solve' ? runLabel : `${NEED_TEXT[need].link} ›`)

export default function InvestmentCaseRunPanel({ run, report, mode, known = [], stateShown = false, notRunText, inline = false, disabled = false }: {
  run: InvestmentCaseRun
  /** The stored report; null before a run, undefined while it is not read yet. */
  report: InvestmentCaseReportPayload | null | undefined
  mode: 'guided' | 'expert'
  /** Needs another server read already states (the commercial config's
   *  "no site connection"), listed with the refusal's in one checklist. */
  known?: Need[]
  /** The host already shows "Not run yet" (Guided's figure pill, UX 2 on #1886):
   *  the line before a run says only what the case compares. */
  stateShown?: boolean
  /** The line before a run, where the host says what the case gives (Guided's plant result, template-e2e 27). */
  notRunText?: string
  /** The line and the button on one line (a sentence, then its action). */
  inline?: boolean
  /** The case cannot run yet (Guided, before the optimisation); `notRunText` says why. */
  disabled?: boolean
}) {
  const { running, starting, start, blocker } = run
  const runLabel = useProjectRunLabel()
  const noLoad = useNoLoadPlant()
  const busy = running || starting
  // A need another read states stays listed while a wait or "could not
  // finish" line shows too (GK B3 4 on #1761): it is still missing.
  const needs = NEED_ORDER.filter(n => known.includes(n)
    || (blocker?.kind === 'needs' && blocker.needs.includes(n)))
  return (
    <div className={inline ? 'flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]' : 'space-y-1 text-[11px]'}
      data-testid="ic-run-panel">
      {needs.length > 0 && (
        <div data-testid="ic-needs" className={inline ? 'basis-full' : undefined}>
          <p>{NEEDS_LEAD}</p>
          <ol className="list-decimal pl-5">
            {needs.map(need => (
              <li key={need} data-testid={`ic-need-${need}`}>
                {need === 'finance' && blocker?.kind === 'needs' && blocker.detail ? blocker.detail
                  : `${(need === 'solve' && blocker?.kind === 'needs' && blocker.detail) || NEED_TEXT[need].item}:`}{' '}
                <button type="button" className="underline text-link" onClick={OPEN[need]}>
                  {linkLabel(need, runLabel)}</button>
              </li>
            ))}
          </ol>
        </div>
      )}
      {blocker?.kind === 'wait' ? (
        <p className="text-warn" data-testid="ic-blocked">{sentence(blocker.text)}</p>
      ) : blocker?.kind === 'unknown' ? (
        <p className="text-danger" data-testid="ic-error">{couldNotFinish(mode, blocker.detail, blocker.internal)}</p>
      ) : needs.length > 0 || running ? null : report ? (
        <p data-testid="ic-compared">{comparedLine(report, noLoad)}</p>
      ) : report === null && run.loaded ? (
        <p className="text-muted" data-testid="ic-not-run">{notRunText ?? beforeRunText(noLoad, stateShown)}</p>
      ) : null}
      <button type="button" data-testid="ic-run" disabled={busy || disabled}
              className="px-2 py-1 rounded bg-accent text-on-accent disabled:opacity-50"
              onClick={start}>
        {running ? RUNNING : blocker?.kind === 'wait' ? 'Try again' : 'Run the investment case'}</button>
    </div>
  )
}
