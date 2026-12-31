# Expert: goals, limits, CO2, money

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

All 54 functions of this task are also in tasks 50 and 51 (steps 9 and 11 to 13). This task arranges them under "Limits" of the Expert tree. Finance reads it because of the money inputs.

**Files today (what may still be alive):** `pages/SolverSettings.tsx` blocks (goal, reliability, reserve, CO2, economics, island, basis), `pages/solver/`, `components/studyBasis/`, `components/reliabilityGoal/`, `pages/Campus*Section.tsx` input parts, `pages/results/investment/FinanceInputsEditor.tsx`, `pages/commercial/ParticipantsDesigner.tsx`. Each is deleted by task 50 or 51; anything of them still imported is deleted here.

**New in `pages/expert/limits/`**

| Tree node | Shows | Same fields as | Functions |
|---|---|---|---|
| Goals | goal per need "Hours without supply (LOLE)", time without the grid, cost of a missed hour, "Loss of one unit (N-1)", k largest, room on the import, operating reserve, reserve margin, zone cap, renewable share, what to minimise, reserve commitments | step 9 (task 50) | C40, C50, D23, D25, D30 to D34, D37, D43, D73, H15, N09 |
| Site and grid rules, Technical limits | grid code with its limits and their clause, page and quote; connection limits; contingency list; harmonics; loss of a line or transformer; island scenarios, presets, grid-forming settings; control strategy; study basis with criterion, source and reason; own limits; fuel limits; draft of the electrical file | step 11 (task 51) | A17, C48, D22, D39, D40, F02, F06, F07, F09, F10, F13 to F16, F39, F40, F42 to F45 |
| CO2 | limit, target and price per year, removed CO2, grid intensity | step 12 (task 51) | D35, D36, E29, E30, E31 |
| Money | budget per year, rates, money year, inflation, lifetime, timeline, phasing, escalation, loans, tax, subsidies, end value, parties, splits, lines, volumes | step 13 (task 51) | A75, B13, E27, E28, E33 to E39, E43, E44, E57, E58 |

Expert arrangement: per-year values (CO2, budget, connection, prices) as one table with a column per expansion year; all rows open; each limit with its source and, after a run, "kept" or "missed" beside it with a link to the result.

**States:** as in tasks 50 and 51; in addition "a study that needs this limit is switched off" (the limit stays, the result carries no verdict that needs it).

**Tests:** every field of these sections has one place in Expert with the same stored value and text key as in Guided; the goal typed here reads the same on step 9, the result and in the assistant; the term in brackets comes from the same text entry as the plain word; a per-year table writes the same values as the Guided entry; shares save only at 100 %; Finance's check: every money input of `finance/` in the server's input list has its field here and in step 13; old pages no longer imported.

**Pictures:** each node beside its Guided step; per-year table with six years; both themes.

**Slices:** (1) Goals, about 900; (2) Site and grid rules and Technical limits, about 1,400; (3) CO2 and Money with per-year tables, about 1,300.

**Waits for:** task 60, tasks 50 and 51 (their slices in the same order).

**Depends on the owner's approval of the redrawn pages:** the arrangement of each node and the per-year table. Everything else follows the Guided orders.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** ExpertLimits. Tree under Limits: Reliability, Outages and maintenance, Technical limits, CO2. Reliability: the three level cards with the term in brackets, the cost chart of calculated points only ("Full point: your goal"), open groups Main values, Reserves, How outages are simulated, closed "Goal, other ways to say it" and "Reserves, more".
