# Guided step 14: check and calculate

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/hubDesign/IntegratedRun.tsx`, `RunGridChecks.tsx`, `shared/GoalStudyRun.tsx`, `useGoalStudy.ts`, `studySteps.ts`, `runWords.ts`, `AssumptionsCard.tsx`, `ExpertOnlyLines.tsx` (303), `pages/IssuesPanel.tsx` (720), `components/flowScope/` (scope cards), `components/RunFromReadiness.tsx`, `components/studyChain/` (`StudyChainWorkspace`, `StudyChainStepper`, `stageChain.tsx`, `StageOpeners.tsx`), `components/runStatus/`, `layout/RunControls.tsx` (moved by task 14), hooks `useRunGate`, `useProjectRun`, `useRunEstimate`, `useStudyAbort`, `useProjectFlow`, `useStaleRunKinds`, `pages/results/LoopDrawing.tsx`, `LoopNotStarted.tsx`, the solver block of `pages/SolverSettings.tsx`.

**New in `pages/guided/check/`** (heading: "Ready to calculate?")

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `CheckList` | one row per step with its main values and "n assumed"; unseen steps with "Accept template values"; the count of assumed values from one source (the same number as on the step list, the result and the report) | C28, D15, F56, F57, C30 | `AssumptionsCard.tsx`, `ExpertOnlyLines.tsx`, `StepRail` state code |
| `Findings` | missing or wrong inputs from the server's check, each with its field's name and a link that opens the field; "could not check" is its own state; one-click fix where the server offers one (D12's place); data request list to download | A33, A79, C41, C63, D11, D12, D13 | `IssuesPanel.tsx` |
| `WhatRuns` | the chain that one Calculate runs, in plain words: sizing, reliability, load flow and grid checks, money; a study that does not apply says why (N16); estimate of the time, announced if over 24 hours | D01, D06, C45, N16 | `components/flowScope/`, `studySteps.ts`, `StudyChainStepper.tsx` |
| `Calculate` (`frame` control, the page's one red button; in Expert always in the toolbar) | start, progress per part with time left, draws done (N18), log, stop; several projects queued; "goes on in the background" | D02, D03, D05, D07, D55 to D57, D61, E49, F17, F36, F38, F41, H52, N18 | `IntegratedRun.tsx`, `GoalStudyRun.tsx`, `layout/RunControls.tsx`, `RunFromReadiness.tsx` |
| "More" (Expert: Studies, task 63) | solver and its limits, whole year or windows, losses, unit commitment limits, network reduction, AC load flow after sizing, compare architectures, EMT upload, own extra code (D44's place), save or revert these settings (D17's place) | B15, D17, D18, D19, D21, D26, D29, D44, F35, F48 | the solver block of `SolverSettings.tsx` |
| warning | battery cells fail sooner than the sizing assumed | E42 | - |

**The rule for Calculate, the same in both modes:** only a missing or wrong input blocks. Unseen steps and assumed values never block; they are listed and counted.

**States:** all looked at; steps unseen; inputs missing (Calculate off, each reason opens its field); check could not run; calculating (part, progress, time left, Stop reachable); stopping; partly finished (which parts, why); failed with cause and link; finished (the page offers the result, never jumps by itself); result out of date since; queued behind another project; view only; calculation running started by someone else.

**Tests** (G1, G4, F12): Guided and Expert send the same request for the same project; Calculate is blocked only by a missing or wrong input, with words that open the field; a double click starts one run; a failed check reads "could not check", never "no findings"; the count of assumed values equals the result's and the report's; "Accept template values" marks the steps looked at and changes no value; a study that does not apply never counts as passed; progress never shows a full bar while running; Stop works during the draws; a finished run does not move the user; a refused start shows the server's sentence. Browser test: three templates from step 1 to a result.

**Pictures:** the check page with nothing missing, with unseen steps, with findings; calculating at three moments; partly finished; failed; both modes and themes; 1024 × 700.

**Slices:** (1) `CheckList` and the one count of assumed values, about 1,200; (2) `Findings`; deletes `IssuesPanel.tsx`, about 1,300; (3) `WhatRuns` and `Calculate` with progress and stop; deletes `IntegratedRun.tsx`, `RunControls.tsx`, about 1,500; (4) "More" settings and the queue of several projects, about 1,200.

**Waits for:** task 50; task 81 (one run for every site) for the single chain; until then `Calculate` starts today's runs in today's order through the same control. Slices 1 and 2 need only tasks 14 and 16.

**Depends on the owner's approval of the redrawn pages:** the look of the check rows and of the progress, the words of "what runs". The rule for Calculate and the one count do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** G13Check, Calculating, Failed. "Ready to calculate?": one row per step with its summary, "N assumed" and "Change"; closed rows "Assumed values" and "How it calculates"; the red button is "Calculate". Calculating and Failed as in order 15.
