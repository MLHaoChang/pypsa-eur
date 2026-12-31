# Groups of loads, each with its own rule, switched off in order

Status: ready-for-agent
Blocked by: 10, 25, 29
Size: 3 PRs, plan first
Can start before the new pages: no, after 25 and 29; the plan can be written now

Package B5 a of `../plan.md`, step 4 of its order. Builder track: **Reliability**. Led by: planning lead. Reviewed by: GK A2, GK GridSpine, SP18.

## What

Checked on master 01dbd662: a load is critical or not, and has one trip frequency. The own-site template refuses a UPS smaller than all that must stay on (`eh_site.py:341`), also for loads that can stand a break of ten seconds.

Each load or part of a load says: no break, a break of x seconds, a break of x hours, or may be switched off; and its place in the order of switching off. Asked in MW, by name, never as a share (STAY-ON-PER-LOAD-1).
PR 1: the plan and the reliability run switch off in that order, and the result gives the hours without supply per group.
PR 2: the island study trips the groups in the same order. The UPS has to carry only the "no break" group, plus 10 %.
PR 3: the two-class projects of today read as two groups with the same result, bit for bit.

## Done when

- 10 MW supply, groups 6 (never), 3 (first off after b), 3 MW (first off): 2 MW missing, only the last group is short, by 2 MW.
- An own site with 1 MW "no break" of 4 MW that must stay on accepts a UPS of 1.1 MW.
- Every template with two classes: same result as before.

## Takes in

"Order of switching off, several must-run groups", "Changeover kind", "UPS forced at 1.1 x" of the template review

## Not in it

The page (tasks 46 and 50).
