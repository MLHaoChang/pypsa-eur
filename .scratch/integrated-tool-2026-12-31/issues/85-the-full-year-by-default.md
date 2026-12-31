# The full year by default, for every template

Status: ready-for-agent
Blocked by: PR 1: -. PR 2: #3416. PR 3 on: task 25 slice 3 (one generator)
Size: PR 1 measurement; PR 2 concentrator; PR 3 and 4 the other templates
Can start before the new pages: yes: PR 1 now, PR 2 once #3416 is on master

Package B1 of `../plan.md`, step 2 (PR 1 and 2), 3 (the rest) of its order. Builder track: **Full year**. Led by: planning lead. Reviewed by: GK A2, SP18, Finance for the tables, the owner for every moved result.

## What

Owner (FULL-YEAR-1): the full year wherever the whole run stays under 24 hours; fewer hours only as a marked preview; the result always says which hours were calculated.

Checked on master 01dbd662: the data centre, both microgrids, both hydrogen templates, ammonia and the own site calculate one week from 1 July (`eh_templates.py:39`, 168 h). The concentrator takes 1,030 h from early September (`eh_concentrator.py:96`); none of the 300 hours of 2027 in which its grid is cut lies in them. Only the hybrid plant calculates the year.

**PR 1, measure.** Per template: plan, reliability run, grid checks and the whole integrated run on the full year, time and memory, on the server's kind of machine. For process sites also with real starts and stops: #3416 states that a plan over every hour of a year keeps the old method without them. So "full year" and "real starts" may exclude each other there. Measure both ways, and the way in between: sizes from the year, starts and stops checked on it.
**PR 2, concentrator.** Its year exists as a builder option (`time_base="year"`). It becomes the default if the measurement allows. Otherwise a window that contains the cut hours, with proof that its weights give the year's cost and product.
**PR 3 and 4, the others.** A year isn't the same week 52 times. Load, sun, wind, heat and prices need their seasons for the site's place; the series come from the library and task 47, each with its source. Added to the template's data after task 25's generator, so that it isn't built twice.

Every PR: the hours calculated stand beside the verdict, tank and battery sizes, and in the report. A preview can't read "reached" (as issue 52 does for averaged steps).

## Done when

- The table of PR 1 is with the coordinator before PR 2 starts.
- The concentrator's result contains the 300 cut hours of 2027.
- Old and new per template: cost, sizes, missed load and product, reliability, run time; to the owner before each goes live.
- A test names every event a template asks about (cut hours, peak day, winter) and finds it in the hours calculated.

## Takes in

`.scratch/mining-default-window/spec.md`; "Hours calculated" and "Non-firm connection 2027" of the template review

## Not in it

The page that shows and changes the hours (tasks 47 and 52).
