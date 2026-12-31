# Guided steps 9 and 10: goal, outages, maintenance

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/hubDesign/IntegratedGoal.tsx` (417), `cards/GoalCard.tsx`, `goalCardWords.ts`, `designGoalWords.ts`, `components/reliabilityGoal/` (`ReliabilityGoalEditor` 338, `ReliabilityGoalSummary`, `SiteTypeSelect`), `hooks/useReliabilityGoal.ts`, `useSharedGoal.ts`, `store/designGoalStore.ts`, `utils/stageGoal.ts`, `pages/solver/ScucSettings.tsx`, `OperatingReserveBlock.tsx`, `OffGridConstraints.tsx`, the reliability and reserve blocks of `pages/SolverSettings.tsx` (2,659), `pages/results/CommonCauseSection.tsx`, `MaintenanceSection.tsx`, `StressScenarioEditor.tsx`, `AssumedDataLines.tsx`, outage fields in `layout/properties/`, `components/series/AvailabilityEditor.tsx` (gone with task 47).

Each step is one page under `pages/guided/`, drawn with `ui/` parts from the fields of `texts/fields.ts` (task 16): one question as heading, the four or five values that matter in view, the rest in closed rows whose summary names the main value and "n assumed". A value shows its source mark; the step list shows "looked at" and "n assumed". The Expert side of the same fields is tasks 60 to 62.

| Step | Heading | In view | Closed rows | Functions | Replaces, deleted in the same slice |
|---|---|---|---|---|---|
| 9 Reliability | "How reliable must it be?" | the goal per need from the Goal shape (task 10): hours without supply a year (Expert: "(LOLE)"), with the site type's suggestion marked assumed; how long the site must last without the grid; what a missed hour costs, with a sourced suggestion | loss of one unit (Expert: "(N-1)"), of the k largest; room on the grid import; operating reserve; planning reserve margin; cap on energy not supplied per zone; smallest renewable share and island limits; what to minimise; after a first run: "what does a stricter goal cost?" (GOAL-CURVE-1, task 32) | C40, C50, D23, D25, D30 to D34, D37, D43, H15, N09 | `IntegratedGoal.tsx`, `GoalCard.tsx`, `components/reliabilityGoal/`, `ScucSettings.tsx`, `OperatingReserveBlock.tsx` |
| 10 Outages and maintenance | "What can fail, and when is it serviced?" | per kind of equipment: failures a year and repair time with their source; "n assumed" | assumed ranges, good and bad case; where the data came from; common causes; maintenance windows (one field: B27 and D49 are the same stored value); grid outages and their data (one field with E41); normal and emergency events; stress cases with an own case and its factors (D50's place); own risk rows | B27, D16, D24, D46 to D50, D65, D73, E41 | `CommonCauseSection.tsx`, `MaintenanceSection.tsx`, `StressScenarioEditor.tsx`, the outage rows of `layout/properties/` already gone with task 20 |

The goal is set here once; every other page shows it with a link.

**States:** no goal set (said in the four marks' words, Calculate is not blocked but the check page names it); goal assumed from the site type until typed over; goal per need differing; a goal the template cannot reach with what may be built (known only after a run: shown on the result); outage data missing (assumed range used, counted); a common cause naming a unit that no longer exists (named, blocks); view only; unsaved typing kept when leaving the page.

**Tests** (G3): the one stored goal reads the same in Guided, Expert, the result and the assistant; an assumed goal stays marked until typed over; Guided shows the plain word only, Expert the word with the term in brackets, from the same text key; maintenance windows and grid outage data exist once (a test over `functions.tsv` doubles B27 and D49, E41); the cost of a missed hour defaults to the sourced suggestion, marked assumed, never silently 0; a change of a common cause or window marks the result out of date; only edited fields are sent.

**Pictures:** steps 9 and 10 in view and with rows open, Guided and Expert side by side for the terms, light and dark; several needs with their own goal; each state.

**Slices:** (1) step 9: goal per need, time without the grid, cost of a missed hour; deletes the goal card and editor, about 1,300; (2) step 9 rows: loss of a unit, reserves, margin, import room, about 1,300; (3) step 10: failure data per kind with sources and ranges, about 1,200; (4) common causes, maintenance, grid outages, events, stress cases, risk rows, about 1,500.

**Waits for:** task 14, task 10 (Goal shape), task 29 (reliability base) for N09 and the outage data per kind. Slice 1 needs only tasks 10 and 14.

**Depends on the owner's approval of the redrawn pages:** how the goal is asked (a number, a choice of levels, or both), the plain words, which rows are closed. One place for the goal does not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** G08Reliability, G09Outages. Step 9: three level cards (Good 99.9 %, High 99.95 %, Very high 99.99 %), "What would a stricter goal cost?" (off until the first calculation, with that reason), three fields, "Own goal for each need". Step 10: one table Equipment, Failures a year, Repair, Maintenance; "Also test these cases" with five ticks.
