# Sensitivities: "also try" any value, calculate all, see what matters (owner, 1 January 2027)

Status: ready-for-agent
Blocked by: 105 PR 2, 106 PR 2, 107, 109, 110, 111; the "not drawn" pages below need a drawing first

Extends 37, 43 and 105 to 111; builds no second table, queue or compare. Builder tracks: **Scenarios**, **Scenarios together**, **Assistant**. Led by: planning lead; pages: page lead. Reviewed by: GK app, SP17, Security, Design check.

## What

Owner: base case 4 hours, also try 2, 6, 8; scenarios inside the project, compared with the base; easy in Guided, Expert and by chat; "generic"; prioritised, side by side or one after another. A battery's hours is the example, never a special case in code.

- **Guided.** Beside any value "Also try...": 2, 6, 8 gives one scenario for each. "What if?" before Calculate: the list, order by dragging or buttons, estimated time, side by side or one after another, "Calculate all". Result: base against each as chart and table, and which value matters most.
- **Expert.** The same from a value's menu and in the scenario table; also a range from, to, step; two values combined, with the count shown before they are made and a cap.
- **Assistant.** Proposes the list; one approval adds and runs it; never more than the approved list, and it never confirms unusual values.
- One value at a time by default.

## On master (e09511f584), ordered, missing

| Part | On master (`pypsa-gui/backend/`) | Ordered | Missing |
|---|---|---|---|
| Difference table, tree, two rows combined | `services/scenario_table/__init__.py:Table` (`add`, `combine`, `resolve`) | 105 PR 1 done | PR 2: stored as branches, routes (37) |
| Scenario as a project | `routers/projects.py:create_scenario` (full copy) | | difference only (37) |
| List or range of values to scenarios | none (`Table.combine` takes ready cells) | CX-041 (typed cells), CX-177 (structured request, cap 24) | CX-197 |
| How many at once | `services/run_slots.py:run_slots` | CX-133 | queue uses it (106 PR 2, 3) |
| Order and time by the user's priority | `services/solve_queue.py:SolveQueue.enqueue` (first in, first out) | CX-127 (what starts; own time guess) | CX-198 |
| Calculate all | `services/study_chain/bundle_run.py` (three, one after another) | CX-127, CX-144 (reuse), CX-099 (progress) | route (107), reuse wired (108) |
| Compare and export | `services/compare/many.py:table`, `rank` | CX-100, CX-048, CX-049, CX-178 | records feeding it |
| Which value matters most | `rank` orders scenarios only; `services/ic_sensitivity.py` is money of one case | none | CX-199; chart not drawn |
| Pages | `frontend/src/pages/ScenariosPanel.tsx` | CX-097, 098 (pictures 65, 66, 91 to 93) | see below |
| Assistant | `services/workflow_tools.py:run_sensitivity_sweep` | CX-177 | approval card and run (111) |

## Pages not in the approved set (draw first)

"Also try..." beside a value and in a value's menu; the "What if?" step before Calculate (order, time, at once); range from-to-step; combining two values with count and cap; the "what matters most" chart. Drawn already: table, tree, "+ Scenario", "+ Value", "At once" (Expert, 65), progress, stop, base-against-scenarios chart and table.

## Rules

- The base case is never changed; a scenario stores only its difference.
- A value is checked by the same rules as typing it, with the same unit and limits; one that doesn't apply is refused with a reason.
- A failed scenario doesn't stop the others. One that can't reuse earlier results says so. Results out of date are marked.
- Found on 1 January: the table accepts -1 hours for `StorageUnit max_hours` (`services/asset_schema/ranges.py` has no range for it). A range belongs there, for every path, not in scenario code.

## Done when

- In Guided: "Also try 2, 6, 8" on a battery's hours, order changed, "Calculate all", base against three with the ranking, base unchanged. The same with a price, in Expert and by chat.
- A failed scenario shows its cause; the other results stand.

## Tests

One walk per way in (Guided, Expert, chat) ending in the same stored differences; mutants: the base is written; a fourth scenario runs after three were approved.
