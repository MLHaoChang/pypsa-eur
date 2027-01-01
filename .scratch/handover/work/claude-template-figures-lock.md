# claude/template-figures-lock

Goal: task 25 of the one plan, slice 1: a test that locks the figures of every shipped template, so that a change which moves one has to show it. Stacked on #3618 (`claude/template-figures-binding` @68822175), whose `open_as_project` it uses; it opens as a PR when #3618 is on master. Reviewer: GK A2.

## Done

- `pypsa-gui/backend/tests/test_template_figures_lock.py`
  - `test_the_inputs_of_a_template_are_as_locked`: what goes into the solve, from the project the app makes, no solve: time steps, every unit with its values and series, solver settings, island file. Nine templates in 12 seconds; runs with the quick tests.
  - `test_the_solved_figures_of_a_template_are_as_locked` (`live_solve`, `slow`): cost, CO2, energy and sizes as `template_figures.py solve` writes them, within 0.01 %. Interchangeable generators are held by their sum.
- `pypsa-gui/backend/tests/test_template_study_lock.py` (`live_solve`, `slow`): the Energy Hub study of every template, first look 500 draws, seed 0: verdict, hours without supply and cost, per stage. "fail" today: both data centres and the staged concentrator (its first stage); the file says so. The IPP hybrid has no study figure ("not established").
- Lock files `tests/fixtures/template_figures/inputs.json`, `solved.json` and `study.json`; written anew with `TEMPLATE_LOCK_WRITE=1`. Each was written in one run and held in a second.
- Time on four cores: solved lock 3.5 minutes, study lock 7 minutes.

Totals locked: eh_datacenter 48,127,671; eh_datacenter_staged 630,881,504; eh_h2_hub 7,775,921; eh_h2_hub_staged 170,231,480; eh_ammonia_staged 176,431,536; eh_microgrid 3,574,237; eh_microgrid_staged 46,127,512; eh_concentrator_staged 235,073,117; eh_ipp_hybrid -6,069,372.

## Where the slow locks run

- The full suite of a batch's pull request has no marker filter, so it runs all three locks.
- The affected tests of an ordinary pull request run the quick and the solved lock when a template builder (`project_templates/eh_*.py`) or a lock file changes, and the study lock when `template_figures.py` or a lock test changes. A change to the solver alone does not select them there: the batch finds it.

## Next step

The pull request is open or about to be; reviewer GK A2. Then slice 3 of the plan.

## How to test

From `pypsa-gui/backend`: `python -m pytest tests/test_template_figures_lock.py tests/test_template_study_lock.py -p no:cacheprovider` (all), `-m "not slow"` for the quick part.
