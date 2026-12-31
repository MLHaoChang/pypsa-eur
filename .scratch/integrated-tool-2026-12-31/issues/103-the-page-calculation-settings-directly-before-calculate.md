# The page "Calculation settings", directly before Calculate

Status: ready-for-agent
Blocked by: the owner's yes to the new design; tasks 14 and 16; 93; its fields for the ways: 94's table; before task 52's slice 4 and task 63
Size: 2 PRs, about 800 lines each (Guided, then Expert)
Can start before the new pages: no: a page

Owner, 31 December 2026: FINAL-SETTINGS-1, SOLVE-YEARS-1. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Guided steps 9 to 14**. Led by: page lead. Reviewed by: GK app, SP17, Design check, GK A2 for the words of the ways.

## What

Replaces: the part "More" of `../orders/52-guided-step-14-check-and-calculate.md` (its slice 4) and the solver settings of task 63. Those two don't build them; they link here. Today's `pages/SolverSettings.tsx` is deleted in the same PR (rule 5).

One page in both modes, the last one before the check and Calculate. Everything that says **how** it is calculated, nothing that describes the site:

1. **How are several years planned?** Three choice cards: all years together; stage by stage; stage by stage with a look ahead (Expert adds the terms in brackets). Under each, one line: what it means for this project ("3 stages; about n minutes"), from task 94's table. With one year the question isn't shown. The row for the look ahead holds the number of sample weeks. A way that an engine of this run can't follow shows that engine's sentence from `planning_way.py` on the card, before the check does.
2. **Which hours are calculated** (task 85): full year or a marked preview.
3. **What the run contains:** sizing, reliability, load flow and grid checks, money (the scope cards of today).
4. **Closed rows:** solver and its limits, accuracy, hours in windows (one year only), losses, unit commitment limits, network reduction. In Guided each closed row's summary names its main value and "template value" or "yours".

Stored where it is stored today (the project's solver settings); the page adds no store. Read tool and change card for the assistant in the same PR, with read-back (rule 8).

## Done when

- Guided and Expert send the same request for the same project.
- Every setting of `SolverConfig` that a user could set before has a place here or in a step named in `functions.tsv` (the test of task 16 covers it).
- Changing the way marks plan, loops and design out of date.
- Pictures in both modes and themes, 1024 × 700; words and controls in view counted.

## Tests

As task 52's: same request in both modes; a refused way is visible before Calculate; the count of assumed values includes this page's rows.

## Not in it

The findings and the button (task 52, task 102).
