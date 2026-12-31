# Result page: answer, site and need

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/Results.tsx` (1,261), `pages/ResultsViewer.tsx`, `pages/results/SummaryTab.tsx`, `HeadlineStrip.tsx`, `AggregatedOverview.tsx`, `IntegratedDesignTab.tsx`, `IntegratedDesignTables.tsx`, `IntegratedDesignCurve.tsx`, `IntegratedDesignTake.tsx`, `SizedDesignTable.tsx`, `NotSolved.tsx`, `RunBoundView.tsx`, `resultTabs.ts`, `groups.ts`, `sectionWords.ts`, `resultsOutOfDate.ts`, `pages/hubDesign/cards/ResultsCard.tsx` (491), `ResultsHeadline.tsx` (360), `PlantResult.tsx`, `WhyThisNumber.tsx`, `ImproveCard.tsx`, `FrontTile.tsx`, `BusinessCaseTile.tsx`, `AssumptionsBehindResult.tsx` (423), `ChaptersSection.tsx`, `headline.ts`, `verdictWords.ts`, `noVerdict.tsx`, `components/StageGoalList.tsx`, hooks `useResultsStatus`, `useResultsOutOfDate`, `useResultsWindow`, `useRunOutcome`, `useIntegratedDesign`.

**New in `pages/result/`; everything on it is read from the one result record (task 12), the page decides and computes nothing**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `Answer` | headline with verdict, worst year and need ("2.7 h, worst in 2034, cranes"); beside it the realistic site (`views/`, task 19) with new units marked and the year slider; "reached only with assumed values" beside the verdict; the four marks (N24) | C21, D52, G07, G08, N24 | `ResultsHeadline.tsx`, `ResultsCard.tsx`, `SummaryTab.tsx`, `HeadlineStrip.tsx`, `headline.ts` |
| `GoalBar` (`ui/`) | hours without supply before and after against the goal, per need; "not decided" with its range and how far the draws went | N11, C49 | `StageGoalList.tsx`, `noVerdict.tsx` |
| `ThreeFigures` | investment, carbon-free share, grid checks (n of m passed), each with period and a link to its group in "All results" | G07 | the tiles of `ChaptersSection.tsx`, `FrontTile.tsx`, `BusinessCaseTile.tsx` |
| `EnergyFlow` | one picture of the energy flow over the year, following the slider | G02, G03, G14 | `AggregatedOverview.tsx` |
| closed rows | first "Equipment by year" (one table: unit, size per year, new or existing, cost); then "What was assumed" (count, gaps first); limits kept or missed; "Why this number"; earlier runs | C30, C32, C43, G10, G06 | `SizedDesignTable.tsx`, `IntegratedDesignTables.tsx`, `AssumptionsBehindResult.tsx`, `WhyThisNumber.tsx`, `PlantResult.tsx` |
| actions | "Use this design" (shows the whole list first, writes the Taken design layer of task 09, can be undone); on a new unit "Keep in my plan" and "Do not build this"; "Change an input" asks once: here or in a new scenario, old figures stay beside the new; evidence of the run as a file | C37, C44, G11 | `IntegratedDesignTake.tsx`, `ImproveCard.tsx` |
| `ResultShell` | the door to "All results" by group (tasks 54 to 57) and the place for "Explain this result" in each group (button appears with task 66) | G01, G05, G09 | `Results.tsx` shell, `resultTabs.ts`, `groups.ts` |

Results on diagram, map, plan and 3D (G09) are the views of tasks 18 and 19 with "result" switched on; no second picture here.

**States (each with its own text, never hidden):** no result yet (what is missing, the way to the check page); calculating; partly finished; failed with cause; out of date (what changed; figures stay, dimmed; no pass mark); goal reached; reached only with assumed values; not reached (by how much, worst year and need, what would help); not decided (range, draws); no goal set; area within the margin; area exceeded; a limit missed; an earlier run shown (named, never "latest"); several stages; view only (no "Use this design").

**Tests** (R1, R2, R11): every figure on the page equals the result record, for every template (the page parses and computes nothing; a source test as today's `IntegratedDesignTables`); goal missed, not decided and area exceeded each have their own text; out of date never together with a pass mark; a missing figure gives its reason, never 0 and never a dash alone; the count of assumed values equals the check page's and the report's; "Use this design" shows the list first, marks what it fixes, and undo restores; changing an input from here asks once and keeps the old figures; the headline names worst year and need from the record; an earlier run stays shown until the user opens another; at most three figures and one red button in view (the guards of task 13). Browser test: three templates, result page against the record.

**Pictures:** the page for reached, not reached, not decided, out of date, area exceeded; Guided and Expert (Expert: the same figures as panels); light and dark; one stage and several; 1024 × 700; phone (read only).

**Slices:** (1) `ResultShell`, `Answer` with headline and marks, states "no result", "calculating", "failed", "out of date", about 1,400; (2) site beside the answer with slider, `GoalBar`, `ThreeFigures`; deletes the Guided results cards, about 1,400; (3) `EnergyFlow`, about 900; (4) closed rows: equipment by year, assumed, limits, why; deletes `SizedDesignTable.tsx` and the integrated design tables, about 1,400; (5) actions: use this design, keep, do not build, change an input, evidence; deletes `IntegratedDesignTake.tsx`, about 1,200.

**Waits for:** task 12 (result record), task 20 (card), task 81 (one run), task 19 for the site picture; the area texts for task 41, the money figure for task 39. Slice 1 can be built on task 12 alone.

**Depends on the owner's approval of the redrawn pages:** almost all of the look: the headline's wording, site beside the answer, which three figures, the energy flow picture, the order of the rows. That the page only prints the record, the states and their never-hidden texts do not.
