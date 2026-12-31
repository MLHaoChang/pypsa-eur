<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-over: claude/nearest-store-first (PR #3631, task 80)

## Goal

Where product stores stand one behind the other before a delivery, the store nearest to the delivery fills first. Plan: `.scratch/integrated-design/p11-part1-concentrator.md` on `claude/product-reliability`, with three corrections by GK A2 (in the PR text).

## Done

- The rule, its tests and the release note: 8df8b9d7. `scripts/coord/prepush.sh` passed on it.
- fdb00005: the three cases now use GK A2's own inputs (its plan answer of 31 December, which reached the builder after the PR was open) and give its figures: battery 41.0 MWh (40.6 at 97 %; 60.0 with the last store worth 1.1), two ways to the quay 0 t (240 t with "same loads"), second mill 1,500 t in the shed (10 %: about 1,494.7 t here, 1,495.3 t with the first patch). Added: two stores at one bus, and the module text on a later store that can fail itself. `prepush.sh` on it: all steps passed, the random-order step was cut at its time limit with no failure.
- Measurements, mutants and the review of the diff: in the PR text. The mutants were run before fdb00005 and not again.
- Review asked of GK A2 on 8df8b9d7; no verdict yet. CI on 445de971 finished with nothing red.

## Next step

1. Tell GK A2 the new head (fdb00005 or later) and what changed since 8df8b9d7; get its verdict.
2. Then the second pass (engine), then Security's word if `scripts/coord/premerge.sh 3631` asks for it.
3. `premerge.sh 3631`, then "ready for batch <sha>" to the merge lead. The PR has the label `lands-in-batch`.
4. Other PRs in `services/adequacy` land first; merge master once, when the merge lead names the commit.

## Open conditions and questions

- GK A2 (plan answer): the later store must reach a load; "loses no more over time" stays; two stores at one bus: neither is later, with a test; the module text says that a later store that can fail itself is still filled first; no test on master's 450 t. All five are in fdb00005; GK A2 has not confirmed them.
- At 1 % a step the concentrator delivers a little less in time than at 10 % (85.8 % against 87.1 % in eight years). Asked of GK A2, no answer yet.
- Not counted: how often a concentrator year ends "not decided" over 100 years or more. A fixed order of the two equal mills goes to GK A2 with its proof first.
- Not checked: whether `read_system` can hand over a port with a factor of exactly 0 (two surviving mutants in `_reached` differ only there).

## The follow-up (mining default window), measurement only, nothing changed

Spec: `.scratch/mining-default-window/spec.md` on `claude/merge-batches-list`. `build_eh_concentrator_staged(T, time_base=...)`, all three periods, HiGHS 1.16.1, 4 threads, gap 1 %:

- default window (3,090 hours): solved in 251 s, cost 207,373,526; PV 40.0 / 21.2 / 20.8 MW, battery 4.5 MW in 2030, stockpile extension 800 t in 2030; none of the curtailed hours is in it.
- full year (26,280 hours): not finished after 52 minutes on a machine that ran tests beside it; stopped. No table yet. Run it alone, with a time limit of several hours, before deciding.

## How to test

From `pypsa-gui/backend`: `python -m pytest tests/test_product_store_order.py tests/test_product_system.py -q` (about a minute; one test solves the concentrator template). All product tests: `tests/test_product_*.py`, about 9 minutes on 4 cores with `-n 4`.

## Measurements (HiGHS 1.16.1)

One draw is a run-in year, the year that counts and 720 h after it; `product_reliability.draw_outages`, then `Dispatch.run`.

| Case | Master 01dbd662 | First patch (10 %) | This branch (1 %) |
|---|---|---|---|
| Ammonia template, 2035, 12 draws, seed 0: in time / with late delivery | 96.00921 % / 98.60936 % | 95.99784 % / 98.60447 % | 95.99784 % / 98.60447 % |
| Concentrator template, 2027, 8 draws, seed 1, every link but the grid connection out 7 % of the time with repairs of 48 h | 52.552 % / 94.935 % (7 draws, one "not decided") | 87.132 % / 99.592 % | 85.812 % / 99.550 % |
| Seconds for one concentrator draw | 59 to 83 | 120 to 186 | 139 to 227 |

Templates with no store behind another (every one but ammonia and the concentrator) get the same plan as on master.

## Half-done files

None.
