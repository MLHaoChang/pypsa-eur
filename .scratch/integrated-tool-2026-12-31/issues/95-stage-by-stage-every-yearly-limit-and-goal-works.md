# Stage by stage: every yearly limit and goal works

Status: ready-for-agent
Blocked by: 93; wave 1 and wave 2 of `../open-changes.md` in `validation_service.py` (27 open PRs touch it); task 25 slice 3 (one path for one stage and several)
Size: 2 PRs, about 700 lines each
Can start before the new pages: yes, after its blockers; no page

Owner, 31 December 2026: SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Several years**. Led by: planning lead. Reviewed by: GK A2, SP18, Finance for the before and after table.

## What

Six rules refuse stage by stage with the reason "each window would get its own share". That holds for windows of hours. In a stage-by-stage solve one solve is exactly one year, which is the unit each of these rules is defined on; `validation_service.py:2635` already says so for the reserve margin.

**PR 1 (energy):** limit on energy not supplied (`:2433`), limit on imported energy (`:2455`), lowest renewable share (`:2488`), carbon-free share (`:2533`). Each builds its row on the year being solved; the refusal goes, the row in `planning_way.py` changes to `works`.
**PR 2 (power and money):** firm power rule (`:2507`, `solver/firm_power.py:480`); outage cases in the plan (`solver/contingency_dispatch.py:1150`); the grid connection with a fee per MW (`commercial/connection.py:231`): the size of earlier stages is kept and only what a stage adds is paid; sizes fixed (`solver/fixed_sizes.py:145`): no refusal, the years are solved one after the other and the result says "Sizes are fixed: each year is calculated on its own".

One shared helper for "the year this solve decides" (snapshots, demand, peak), used by all six, in `solver/myopic.py` or `planning_way.py`. No rule gets its own copy.

## Done when

- For each rule: on a site where the stages don't interact (no unit lives into the next stage), stage by stage gives the sizes and cost of all years together. On the long case the difference is explained.
- What each rule stores for the report covers every stage, not the last one (the same fault as the reserve margin's report, closed here for the margin too: `validation_service.py:2661`).
- Before and after for all templates: none uses stage by stage by default, so no figure moves; proven by the table.

## Tests

Per rule: the limit binds in stage 2 only, and the result shows it in stage 2. Mutant: read the first stage's demand for every stage.

## Not in it

The look ahead (task 96). The loops (task 97).
