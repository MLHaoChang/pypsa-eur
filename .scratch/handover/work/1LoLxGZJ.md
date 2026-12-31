# GK A (74): state note

Session session_01G7qCunXEBnmJim1LoLxGZJ. Engine gatekeeper (gridspine, data centre, investment case, adequacy engine). Reviews plans and PRs, posts verdicts, pushes no code. State: 31 Dec 2026, 11:15Z. GK A2 and GK GridSpine take this area over.

## Open reviews, with heads
| PR | Head | State | What comes next |
|---|---|---|---|
| #3639 a stopped run ends its solve | f7fb0d3d86f43c26470b4b423d3e8b6b0ea4b713 | GK OK | nothing |
| #3408 island ride-through (E1-60) | d7537fab39fca056b1ee4276a489026d94d4632c | GK OK | conflicts with master in `campus_island_report.py` and `solver/island.py`: read the join only, run `probes/j1.py`, `j2.py`, `i1.py`; template table again on the final head |
| #3416 real starts (E1-30) | 0823886ee6b81ee8620448131ec113bdd1ca4d07 | GK NOT OK, 3 asks + 1 of GK A3 | GK A3 has it. On the next head: `w1.py s6.py`, `test_zz_hr.py`, `s6.py`, `s8.py s7.py`, `s9.py s6.py` |
| #3401 site boundary | 8259b633d6f14c763a2ca086fb86ebcbba88f03c | GK OK by GK A3, replaces my NOT OK | nothing |
| #3560 ageing (E5-21) | 072d2cdab39b614d93eaee41f6ebcf324ee8edf5 | GK OK | only if the head moves by more than a clean merge |
| #3455 service years in the grid study | 6e3ab2f3d01062960422bb004bccaf466f480116 | GK OK | the same |

All verdicts are on GitHub. Nothing is read halfway.

## Expected, not here yet
Conditions, word for word: [1LoLxGZJ/conditions.md](1LoLxGZJ/conditions.md).
- **TEST-TIME-1, PR 1** (builder ...ZrneW1KV; branch probably `claude/test-time-idle-waits`): GO with four conditions.
- **Second solve, E1-39 PR 2** (`claude/second-solve`, builder ...SWeBDojd): GO with nine conditions and details. HiGHS 1.16.1 still gave 3 false "no plan exists" in 10,700 models with whole numbers; all three are caught by the second solve. It has to mark plants of several modules with ramp limits as out of date.
- **Old issue 34** (names for the user's own solves, builder ...LWW7U54): GO with N1 to N8; needs second pass and Security.
- **2b, island study freshness** (`claude/island-study-freshness`, builder ...TjMufqy): the builder has F1 to F9; one more case: a tank solved at a fixed size and then made extendable with the dispatch kept.
- **DC 47** (builder ...1s1QvE), in this order: issue 83, the converters' ZX plan, the PR 3 plan. For GK GridSpine.

## For #3416 and #3560, whoever merges second
`stopped_solves` marks a plan when any solve on the way stopped at its limit, also when a later one found the plan; #3560 then refuses the NPV. And #3560 solves each side twice more, with whole numbers where the site has process units. Measure the two examples with process units again.

## Findings without a PR
- **#3560:** put `stopped_solves.aside()` also around `operational_gap.reference` (can wait).
- **#3408:** a site on one bus counts a critical load on a genset's fuel bus in the ride-through sum, a site on several buses leaves it out (can wait, careful side).
- **#3639:** a script that solves with a quadratic cost or `ipm`/`pdlp` at its top level needs `if __name__ == "__main__":` (can wait).
- **Energy flows (after #3431):** a standing loss on the starting stock in the first hour still makes the flows refuse.
- **Grid margin, batteries:** `margin_batteries._planned` doesn't use the assumed life (`y2.py`, low rank).
- **Product system:** `product_system.py` `_unit` cuts minimum times with `int()`; a negative one gives too low a loss.
- **Plants of several modules (#3537):** no plan within the time for tight ramp, start and stop limits at 168 h; the limits of running modules are only in stage 1; the middle solve has no log line.
- **H2 hub:** its NPV moves by 1.1 % between plans of equal cost. A fixed rule should choose, or the text says how far it can move.

## How I test
- HiGHS 1.16.1, the pinned version, first on the path (`shard16.sh`). Older versions give other plans of equal cost.
- One throwaway worktree per check. Read the exit code; `-q` hides the "passed" line.
- At every join: look for new readers on master that still use the old way. Git shows no conflict there (#3401, #3408 and #3416 all had one).
- Try fixed sizes, several buses, two periods with growing load, and a load behind a small feeder. Templates put a price on unserved load, so a fault shows as shedding, not as "infeasible".
- New line in `case_rules` or `network_rules`: run `test_scenario_bundle.py`. Finance: also `tests/qa_*.py`.
- Probes: [1LoLxGZJ/probes](1LoLxGZJ/probes), run from `pypsa-gui/backend`. `i4.py 900 940` and `q1.py 0 60` take a range of seeds; `test_zz_*.py` go into `tests/` for the run. The full descriptions of the sites are in the PR comments.

## Files only I should change
None.
