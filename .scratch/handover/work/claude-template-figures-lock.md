# claude/template-figures-lock

Goal: task 25 of the one plan, slice 1: a test that locks the figures of every shipped template, so that a change which moves one has to show it. Stacked on #3618 (`claude/template-figures-binding` @68822175), whose `open_as_project` it uses; it opens as a PR when #3618 is on master. Reviewer: GK A2.

## Done

- `pypsa-gui/backend/tests/test_template_figures_lock.py`
  - `test_the_inputs_of_a_template_are_as_locked`: what goes into the solve (time steps, and per kind of component the count and the sum of every number), from the project the app makes, no solve. Nine templates in 12 seconds; runs with the quick tests.
  - `test_the_solved_figures_of_a_template_are_as_locked` (`live_solve`, `slow`): cost, CO2, energy and sizes as `template_figures.py solve` writes them, within 0.01 %. About a quarter of an hour for all nine on four cores.
- Lock files `tests/fixtures/template_figures/inputs.json` and `solved.json`; written anew with `TEMPLATE_LOCK_WRITE=1`. Two full runs gave the same figures.

Totals locked: eh_datacenter 48,127,671; eh_datacenter_staged 630,881,504; eh_h2_hub 7,775,921; eh_h2_hub_staged 170,231,480; eh_ammonia_staged 176,431,536; eh_microgrid 3,574,237; eh_microgrid_staged 46,127,512; eh_concentrator_staged 235,073,117; eh_ipp_hybrid -6,069,372.

## Next step

1. The study verdict per template (Energy Hub study, 500 draws, seed 0) as a third lock. The staged data centre reads "fail" in every stage (18.09 hours a year from the one site transformer with its assumed long repair time); the coordinator says this is known, so the lock pins it with that reason beside it.
2. Say in the PR where the slow lock runs (it is not in the affected tests of a push; the batch's full test runs `slow`? check `.github/workflows` before claiming it).
3. No release note is needed for a test-only change unless the reviewer asks; pre-push check; PR against master once #3618 has landed (or stacked, if the merge lead wants it in the same batch).

## How to test

From `pypsa-gui/backend`: `python -m pytest tests/test_template_figures_lock.py -p no:cacheprovider` (all), `-m "not slow"` for the quick part.

## Half done

Nothing is half written; step 1 is not started.
