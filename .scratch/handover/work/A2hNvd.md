# Builder of task 80 (concentrator: the store nearest to the delivery fills first)

Session `session_01G7qCujnAmiR3f763A2hNvd`. Stopped on the coordinator's message of 31 December, 09:10Z. Full note with the measurements: `.scratch/handover/work/claude-nearest-store-first.md` on the PR's branch.

## Task and PR

- Task 80: PR #3631, branch `claude/nearest-store-first`, head `1717495647a40ff5fb90d5073c9d09b35820e169`, on master 01dbd662, label `lands-in-batch`.
  - 8df8b9d7: the rule, tests, release note.
  - 445de971: hand-over note only.
  - fdb00005: GK A2's own cases as tests, two stores at one bus, module text.
  - 17174956: hand-over note only.
- Follow-up, not started as a PR: `.scratch/mining-default-window/spec.md` (measurement only, see below).

## Done

- The rule as GK A2 corrected it (last store worth 1, earlier ones 1 % less per step; a later store takes over only if it stands on every way to a load; one list `Dispatch.reserves`), the note for contracts in shipments, PRODUCT_ENGINE_REVISION 1 → 2.
- The table of figures that move went to the coordinator (delivered 31 December); it is in the PR text.
- `scripts/coord/prepush.sh` on fdb00005: every step passed; the random-order step was cut at its time limit with no failure.
- CI on 445de971: nothing red.

## Unpublished

Nothing. Scratch scripts for the year runs were not committed; the hand-over note on the branch says how a draw is made.

## Next step, and what it waits for

1. Tell GK A2 (`session_01G7qCukHXsgV2UEkGxhWdJd`) the head 17174956 and what changed since 8df8b9d7, on which its review was asked. No verdict yet.
2. Second pass (engine), Security's word if `premerge.sh 3631` asks, then "ready for batch" to the merge lead.
3. Merge master once, when the merge lead names the commit (other PRs in `services/adequacy` go first). The shared engine number is given at landing.

## Reviewers' open conditions

- GK A2, plan answer (GO): the later store must reach a load; "loses no more over time" stays; two stores at one bus, neither is later, with a test; the module text says a later store that can fail itself is still filled first; no test on master's 450 t. All are in fdb00005, none confirmed by GK A2 yet.
- Asked of GK A2, unanswered: at 1 % a step the concentrator delivers less in time than at 10 % (85.8 % against 87.1 %, eight years).
- Coordinator's brief: a fixed order of the two equal mills goes to GK A2 with its proof first; in part 2 a goal reached only through late delivery names the shipment assumption (`LATE_SHIPMENT`).

## Measurements (HiGHS 1.16.1)

- Ammonia template, 2035, 12 draws, seed 0, in time / with late delivery: master 96.00921 % / 98.60936 %; branch 95.99784 % / 98.60447 %.
- Concentrator template, 2027, 8 draws, seed 1, every link but the grid connection out 7 % of the time: master 52.552 % / 94.935 % (one draw "not decided"); branch 85.812 % / 99.550 %; first patch at 10 %: 87.132 % / 99.592 %.
- Mutants on `product_dispatch.py` against `tests/test_product_store_order.py`, before fdb00005: 38 killed, 3 endless loops, 3 survived (in the PR text). Not run again.
- Tests: `python -m pytest tests/test_product_store_order.py tests/test_product_system.py -q` from `pypsa-gui/backend`.
- Mining window (no change made): default window of 3,090 hours solved in 251 s, cost 207,373,526, none of the curtailed hours in it. The full year (26,280 hours, 4 threads, gap 1 %) was not finished after 51 minutes beside other runs and was stopped. No old/new table yet.

## Files only this work should change

`pypsa-gui/backend/tests/test_product_store_order.py`; in `services/adequacy/product_dispatch.py` the functions `_reached`, `_steps_to_the_last` and the lines that use `Dispatch.reserves` and `Dispatch.worth`.
