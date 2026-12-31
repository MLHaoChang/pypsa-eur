# Handoff: E5-21, ageing solar and wind on sites without a grid (2026-12-29)

## State

Paused by the coordinator (USAGE-PRIO-1, owner) until 4 January 2027, 17:00 UTC: no finance review and no building before then.
(Written before the build; the product code is on claude/ageing-both-sides.) There is no product code and no PR. This branch, `claude/ageing-replacement-fuel`, holds the measurement and the plan.

Read `issues/e5-21-ageing-solar-costs-nothing-off-grid.md`, section "Measured again (2026-12-29, master) and plan".
It has the table for the nine templates, the three faults of `_c5_pair` (`pypsa-gui/backend/services/results/finance_case.py`), methods A, B and C, four questions for finance, and the tests.

The issue's first size (0.39 m EUR) and its test "a higher rate lowers the NPV" are wrong: solar that already stands ages in the comparison with today's site too. Use the measured section instead.

## Next steps, in order

1. From 4 January, 17:00 UTC, the coordinator asks the finance reviewer about the method. Its lean, not a verdict: method A, ageing on both sides, export revenue from the same solve.
2. The owner sees the before/after table.
3. Only then product code, tests first. Merge master before starting; the measurement ran on master of 29 December.

## Running the scripts

`e5-scripts/dump.py` solves the templates, `ageing_reference.py` re-solves both sides at 98, 95 and 90 % output, `ageing_table.py` prints the table.
Run from `pypsa-gui/backend` with `PYTHONPATH=.:<repo root>`; without the root, tests that read `gridspine` fail with `island_refused`.
The raw solve results were not kept in git; running the scripts again makes them.

## Finished in the same session

- #3502 (names common-cause groups that are cut down or left out in a period): merged 29 December.
- #3505 (exact lowest cut orders, issue 38 of `.scratch/gridspine-coherence-2026-12-22`): merged 29 December.
- Filed there and assigned to nobody: issues 39 to 43. Issue 43 (a highest effort for the exact cut orders, asked for by Security) is to be agreed together with issue 42 (slow availability figures).
- Left on the page: the text for a "capped" order in `FmecaSection.tsx` can no longer appear for new results; removing it needs the UX reviewer.

## Lesson

Before pushing to a PR that waits to merge, check whether an open batch PR already holds it. A new head invalidates that batch.
