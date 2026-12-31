# The integrated design plans in each of the three ways

Status: ready-for-agent
Blocked by: task 30's first PRs (issue 39: sites in stages); 97; #3602, #3600, #3547 (`integrated_design/`)
Size: 2 PRs, about 700 lines each
Can start before the new pages: yes, after its blockers; no page

Owner, 31 December 2026: SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Search**. Led by: planning lead. Reviewed by: GK A2, SP18, GridSpine.

## What

The integrated design refuses every site in stages today (`integrated_design/engine.py:633`, `integrated_design/reliability.py:401`), so none of the three ways works there. Issue 39 (task 30) opens the stages. This task makes sure it opens them for all three ways and not for one.

- **PR 1:** the search's plan step calls the same "plan once in the chosen way" function as the loops (task 97). The design's record carries the way. A changed way marks the design out of date (`integrated_design/inputs.py`, rule 10).
- **PR 2:** the search across stages. All years together: one candidate set over all years, as issue 39 plans it. Stage by stage: the search is run per stage, with the units of earlier stages fixed; a unit offered in several purchase years is one candidate per stage (`integrated_design/contracts.py:556` already has `stage`). With a look ahead: a stage's candidates are ranked with the cost of later years on sample weeks.

## Done when

- The long case gives one result per way; the result page's record says which way, and which years were only estimated.
- Reliability, load flow and grid checks judge each stage's design, whatever the way (they don't read it; a test proves that their inputs are the sizes only).

## Tests

Matrix rows of task 93. A site where stage by stage must build a unit that all years together avoids; the two results differ and each is right for its way.
