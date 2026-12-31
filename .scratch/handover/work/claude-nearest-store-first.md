<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-over: claude/nearest-store-first (PR #3631, task 80)

## Goal

Where product stores stand one behind the other before a delivery, the store nearest to the delivery fills first. Plan: `.scratch/integrated-design/p11-part1-concentrator.md` on `claude/product-reliability`, with three corrections by GK A2 (in the PR text).

## Done

- The rule, its tests and the release note: one commit, 8df8b9d7. `scripts/coord/prepush.sh` passed on it.
- Measurements, mutants and the review of the diff: in the PR text.
- Review asked of GK A2 on 8df8b9d7.

## Next step

1. GK A2's verdict, then the second pass (engine), then Security's word if `scripts/coord/premerge.sh 3631` asks for it.
2. `premerge.sh 3631`, then "ready for batch <sha>" to the merge lead. The PR has the label `lands-in-batch`.
3. Other PRs in `services/adequacy` land first; merge master once, when the merge lead names the commit.

## Open questions

- At 1 % a step the concentrator delivers a little less in time than at 10 % (85.8 % against 87.1 % in eight years). Asked of GK A2.
- Not counted: how often a concentrator year ends "not decided" over 100 years or more. A fixed order of the two equal mills goes to GK A2 with its proof first.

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
