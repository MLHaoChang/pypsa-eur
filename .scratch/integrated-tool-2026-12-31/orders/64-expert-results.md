# Expert: results

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

All 92 functions of this task are also in tasks 53 to 57: the result parts, their states and tests are built there, from the one result record (task 12). This task arranges them in the workbench: result groups under "Results" of the tree, tables per stage below, loadings on the diagram, filters, one unit in detail.

**Files today:** `pages/Results.tsx` (1,261, shell and Expert tabs), `pages/results/` (120 files, about 59,000 lines: `Dispatch.tsx` 3,788, `CapacityExpansion.tsx` 2,072, `shared.tsx` 1,746, `LoadFlow.tsx` 1,637, `Economics.tsx` 1,481, …), `pages/results/asset/` (one unit in detail), `pages/results/investment/` views, `pages/Campus*Section.tsx` result parts, `components/gridReadiness/` scorecard, `pages/decision/` result pages, snapshot `Results.expertUnchanged`. Each tab is deleted by the task that rebuilds its group (54: equipment and energy; 55: reliability and failures; 56: grid checks; 57: money); what is still imported when this task ends is deleted here.

**New in `pages/expert/results/`**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `ResultTree` | groups and their pages from `frame/steps.ts`, each with its state (current, out of date, not calculated, failed, partly); the answer of task 53 as the first page, shown as panels with the same figures | G01, G05, G06, G07, G08, C21, D52, N24 and the rest of task 53's list | the Expert tab strip of `Results.tsx`, `resultTabs.ts` |
| `Filters` (toolbar) | time window, stage or whole horizon, energy type, earlier run; they hold for every result page and for the views | G02, G03, G04, G10, G14 | the filter bar of `Results.tsx`, `filterContext` |
| `ResultTable` (`ui/DataTable`, below) | the table of the open result page per stage, sortable, with export; a click on a row selects the unit everywhere | the tables of tasks 54 to 57 | - |
| loadings on the diagram | lines drawn as lines with their loading, transformers with loading and tap, voltages; from the record's loadings for the chosen year and hour (views of task 18) | F23, G33, and A43 with task 18 | the result overlays of the old canvases, gone with task 18 |
| `UnitDetail` | one unit: its series and figures, metric choice, export to Excel or CSV, default chart per kind saved | G29, G30, G31 | `pages/results/asset/` |
| group pages, Expert arrangement | Equipment and energy (task 54): C29, C55, G15, G18 to G22, G24 to G28, E61, D68. Reliability and failures (task 55): D53, D54, D58, D63, D64, D66, D67, D69 to D72, D74, G36, C22 to C25, C61, N11, N17, N19, N20, N22, N23. Grid checks (task 56): C36, F19 to F22, F24 to F27, F29, F30, F67, N12, G43, G44. Money (task 57): E45, E46, E48, E50 to E55, E59, E60, N10. Other: C30, C32, C37, C43, C44, C49, D51, G11 | as listed | what the tasks 54 to 57 left of `pages/results/` |

Expert shows more at once than Guided, never other figures: every panel reads the same record and the same text keys.

**States (never hidden, each with a test here too):** no result; calculating; partly finished; failed; out of date per group; goal reached, not reached, not decided, not set; "not available", "not modelled" and "does not apply" told apart, never 0; an earlier run shown and named; a study switched off ("not checked"); view only (no "Use this design").

**Tests** (R1 to R11): for three templates every figure of every Expert result page equals the same figure on the Guided result and in the record (one test that walks all pages); filters change the pages and the views together and never the stored result; a loading on the diagram equals its table row for the chosen hour; an out-of-date group shows no pass mark; exports say "out of date" in the file when they are; one unit's export equals its table; charts follow `ui/ChartFrame` (unit above the axis, period named, no line without a value); nothing under `pages/results/` of today is imported any more; the snapshot `Results.expertUnchanged` is deleted.

**Pictures:** the workbench with the answer as panels; each group's main page; loadings on the diagram; one unit in detail; out of date; both themes; 1024 × 700.

**Slices:** (1) `ResultTree`, `Filters`, the answer as panels; deletes the tab strip of `Results.tsx`, about 1,400; (2) `ResultTable` and the Expert arrangement of equipment and energy, about 1,400; (3) reliability and failures, about 1,400; (4) grid checks with loadings on the diagram, about 1,400 (GridSpine reads); (5) money, about 1,200 (Finance reads); (6) `UnitDetail`; deletes `pages/results/asset/` and what is left of `Results.tsx`, about 1,200.

**Waits for:** task 60, task 53, and for each group its task (54 to 57); slice 4 also task 18 slice 6.

**Depends on the owner's approval of the redrawn pages:** how the answer looks as panels, the filters' place, how many panels stand side by side. That Expert shows the Guided figures from the same record does not.

**Note for the coordinator:** tasks 54 to 59 have no order yet; this one assumes they build the result parts per group, as their task files say.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** ExpertResults. Tree under Results: Overview, Energy, Money, Grid, Reliability, CO2, Decision, Hand over. Overview: verdict, goal bars with the term in brackets, three figures, year slider with the site picture, "Equipment by year" as a table over the stages.
