// A result tab before the network has been solved (UX template audit H2).
// It used to say "Run a simulation (header → Run LOPF)", a button Guided
// hides, so the tab was a dead end there. Now it names what is missing and
// runs the solve from here, through the header's own run path.
import ResultState from '../../components/ResultState'
import ResultsOutOfDate from '../../components/ResultsOutOfDate'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { useStaleRunKinds } from '../../hooks/useStaleRunKinds'
import { useVerdictStudyEntry } from '../../hooks/useVerdictStudyEntry'
import SiteLocationReason from '../../components/SiteLocationReason'
import { useSiteLocationGate } from '../../hooks/useSiteLocationGate'
import { useUIStore } from '../../store/uiStore'

/** Solving changes the network the study ran on, so its results go out of date (UX review N4). */
export const SOLVE_MAKES_STUDY_STALE =
  'If the study has already run, solving makes its results out of date: run the study again afterwards (Goal).'

export default function NotSolved({ what, why, projectRun = false, bare = false }: {
  /** The result, as the subject of a sentence: "Dispatch", "Prices". */
  what: string
  /** An optional second sentence: what the solve has to produce for it. */
  why?: string
  /** The action starts the project's one run (C#04, C#19, DC-STUDY-RUN-1): the study in Guided on a
   *  project with one, whose run the reader then reads; otherwise the dispatch solve. Its button's name,
   *  and whether the study went out of date (edited after it ran), come from `NotSolvedRefusal`. */
  projectRun?: false | { label: string; studyStale: boolean }
  /** Inside a host that pads it already (a hub tile, the campus panel): no padding of its own. */
  bare?: boolean
}) {
  const pad = bare ? undefined : 'p-6'
  const requestRunSolve = useUIStore(s => s.requestRunSolve)
  const requestProjectRun = useUIStore(s => s.requestProjectRun)
  const guided = useUIStore(s => s.uiMode === 'guided')
  const outOfDate = useResultsOutOfDate()
  const noLocation = useSiteLocationGate()
  if (outOfDate) return <div className={pad}><ResultsOutOfDate /></div>
  const verb = /s$/.test(what) && !/ss$/.test(what) ? 'come' : 'comes'
  // A study whose network was edited after it ran is out of date, not "not run" (UX plan GO, point 3).
  if (projectRun && projectRun.studyStale) {
    return (
      <div className={pad}>
        <ResultState state="stale" reason={studyEditedReason(what, projectRun.label)}
          action={{ label: projectRun.label, onClick: () => requestProjectRun(), disabled: noLocation.missing }}>
          {noLocation.message && <SiteLocationReason message={noLocation.message} />}
        </ResultState>
      </div>
    )
  }
  return (
    <div className={pad}>
      <ResultState
        state="not_run"
        reason={`${what} ${verb} from the hour-by-hour solve of the whole network, which has not run yet.${why ? ` ${why}` : ''}${guided && !projectRun ? ` ${SOLVE_MAKES_STUDY_STALE}` : ''}`}
        action={projectRun
          ? { label: projectRun.label, onClick: () => requestProjectRun(), disabled: noLocation.missing }
          : { label: 'Run the solve', onClick: requestRunSolve, disabled: noLocation.missing }}
      >
        {noLocation.message && <SiteLocationReason message={noLocation.message} />}
      </ResultState>
    </div>
  )
}

/** What the project's one run is called where it starts (UX plan GO, point 2): the study in Guided on a
 *  project with one, otherwise the dispatch solve (the header's `project` run, DC-STUDY-RUN-1). */
export function useProjectRunLabel(): 'Run the study' | 'Run the solve' {
  const guided = useUIStore(s => s.uiMode === 'guided')
  const { hasStudy } = useVerdictStudyEntry()
  return guided && hasStudy ? 'Run the study' : 'Run the solve'
}

/** The out-of-date state of a refusal (C#04): the study ran, then the network was edited, and the project
 *  has no solve of its own since. Shown under the "Out of date" pill, so it starts with the cause. */
export function studyEditedReason(what: string, runLabel: string): string {
  const again = runLabel === 'Run the study' ? 'Run the study again' : 'Run the solve'
  return `The network was edited after the study ran, so ${what.toLowerCase()} cannot read its run. ${again} to update them.`
}

/** The campus routes refuse an unsolved project in words ("the project is not solved; solve it and
 *  save, then draft the campus"). Guided has no header run button, so that sentence was a dead end
 *  (UX review N1): show the same state and the same action as a result tab. */
export const isNotSolvedRefusal = (message: string): boolean =>
  /not solved/i.test(message) || isStudySolveRefusal(message)

/** The grid checks' refusal when the study's saved solve cannot be read (C#04: missing, another run's, or
 *  not matching its stamp): its own sentence, with the same action. */
const isStudySolveRefusal = (message: string): boolean => /read the study's solve, but/i.test(message)

/** The server's study-solve sentence without its fix, which the button carries. */
const studySolveReason = (message: string): string => {
  const cause = message.replace(/;\s*run the study again.*$/i, '').trim()
  return `${cause.charAt(0).toUpperCase()}${cause.slice(1)}.`
}

/** Which run the refusal's surfaces read (UX plan GO, point 1). No "Run it": the button sits below. */
export const REFUSAL_FIX =
  'They read the latest run: the study\'s, or the project\'s own solve once the network is edited after the study.'

/** The refusal's cause (no run they can read, DC coherence 04) and its fix: the action starts the
 *  project's one run (the study in Guided with one, else the dispatch solve). */
export function NotSolvedRefusal({ what, refusal, bare = false }: {
  what: string
  bare?: boolean
  /** The server's refusal sentence, when there is one: the study-solve one is shown in its own words. */
  refusal?: string
}) {
  const label = useProjectRunLabel()
  const studyStale = useStaleRunKinds().includes('Study')
  const requestProjectRun = useUIStore(s => s.requestProjectRun)
  const pad = bare ? undefined : 'p-6'
  if (refusal && isStudySolveRefusal(refusal)) {
    return (
      <div className={pad}>
        <ResultState state="unavailable" reason={studySolveReason(refusal)}
          action={{ label, onClick: () => requestProjectRun() }} />
      </div>
    )
  }
  return <NotSolved what={what} why={REFUSAL_FIX} projectRun={{ label, studyStale }} bare={bare} />
}
