// A result tab before the network has been solved (UX template audit H2).
// It used to say "Run a simulation (header → Run LOPF)", a button Guided
// hides, so the tab was a dead end there. Now it names what is missing and
// runs the solve from here, through the header's own run path.
import ResultState from '../../components/ResultState'
import ResultsOutOfDate from '../../components/ResultsOutOfDate'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { useUIStore } from '../../store/uiStore'

/** Solving changes the network the study ran on, so its results go out of date (UX review N4). */
export const SOLVE_MAKES_STUDY_STALE =
  'If the study has already run, solving makes its results out of date: run the study again afterwards (Goal).'

export default function NotSolved({ what, why, projectRun = false }: {
  /** The result, as the subject of a sentence: "Dispatch", "Prices". */
  what: string
  /** An optional second sentence: what the solve has to produce for it. */
  why?: string
  /** The action starts the project's one run (C#04, C#19, DC-STUDY-RUN-1): the study in Guided on a
   *  project with one, whose run the reader then reads; otherwise the dispatch solve. */
  projectRun?: boolean
}) {
  const requestRunSolve = useUIStore(s => s.requestRunSolve)
  const requestProjectRun = useUIStore(s => s.requestProjectRun)
  const guided = useUIStore(s => s.uiMode === 'guided')
  const outOfDate = useResultsOutOfDate()
  if (outOfDate) return <div className="p-6"><ResultsOutOfDate /></div>
  const verb = /s$/.test(what) && !/ss$/.test(what) ? 'come' : 'comes'
  return (
    <div className="p-6">
      <ResultState
        state="not_run"
        reason={`${what} ${verb} from the hour-by-hour solve of the whole network, which has not run yet.${why ? ` ${why}` : ''}${guided && !projectRun ? ` ${SOLVE_MAKES_STUDY_STALE}` : ''}`}
        action={{ label: 'Run the solve', onClick: projectRun ? () => requestProjectRun() : requestRunSolve }}
      />
    </div>
  )
}

/** The campus routes refuse an unsolved project in words ("the project is not solved; solve it and
 *  save, then draft the campus"). Guided has no header run button, so that sentence was a dead end
 *  (UX review N1): show the same state and the same action as a result tab. */
export const isNotSolvedRefusal = (message: string): boolean => /not solved/i.test(message)

export const REFUSAL_FIX =
  'They read the latest run: the study, until the network is edited after it, else the project\'s own solve. Run it, then try again.'

/** The refusal's cause (no run they can read, DC coherence 04) and its fix: the action starts the
 *  project's one run (the study in Guided with one, else the dispatch solve). */
export function NotSolvedRefusal({ what }: { what: string }) {
  return <NotSolved what={what} why={REFUSAL_FIX} projectRun />
}
