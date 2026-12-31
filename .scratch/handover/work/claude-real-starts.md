# Hand-over: claude/real-starts (PR #3416)

## Goal

E1-30, part 2: process units are planned with real starts and stops (on/off whole numbers). The plan falls back to one without them only where none is found; the results say which plan it is, how far it is from the best one, and what that means for the investment case.

## Done

- Master cf449f89 merged in on 29 December (twelve files by hand), then the asks of the reviewers on 6de7a992 (head 0823886e).
- On top of 0823886e, the asks of 31 December:
  - Finance: a stored gap above 100 % is kept; a plan that fell back without a stored gap has none; a damaged stored gap leaves a ranking open.
  - Engine gatekeeper: a ring search that ends without a built plan runs again without real starts (`real_starts.first_search`, also in the sizing loop); with held reserves the order is real starts with the reserves, real starts without them, then no real starts; `test_mip_price_readers.py` lists master's `solver/unsolved_hours.py`.
  - Second pass: `real_starts.reached_gap` reads the gap that was asked of the solve, not a constant; the precision of the NPV counts every year of the case (`starts_flags.flags(n, baseline, years)`); three tests.
- Details per ask: `.scratch/real-starts/pr.md`, sections "After the reviews of ...".

## Next step

1. Run every test file that the PR changes or that names `real_starts`, `stopped_solves`, `solve_isolated` or `uc_check` (about 115 files, more than two hours on four cores). The last full run was on 0823886e; the files changed since then pass.
2. Measure the examples again on this head and on master: `eh_datacenter`, `eh_datacenter_staged`, `eh_h2_hub`, `eh_h2_hub_staged`, `eh_microgrid`, `eh_microgrid_staged`, `eh_ammonia_staged`, `eh_concentrator_staged`; cost, NPV before and after tax, NPV without end value, the two gaps and the times. Put the table into `.scratch/real-starts/pr.md` and `nine-examples.md`. A figure that moves against the approved table goes to the coordinator first. The precision figures grow with the second pass's ask 2.
3. `python scripts/coord/mutants.py` on `module_stages.py`, `process_plan.py` and `real_starts.py` against their tests (not run yet; it changes the working tree while it runs).
4. Renewals from the engine gatekeeper, the second pass, security and finance; then `scripts/coord/premerge.sh 3416` and "ready for batch".

## Open questions

- Second pass, ask 2: the scaling is by the case's years over the modelled years, not discounted. The finance reviewer was asked whether it wants that, the discounted years, or "not known"; no answer yet.
- #3560 (ageing of solar and wind, being reworked) refuses the ageing part of a case when a solve of the plan stopped at a limit. A plan with real starts whose first solve stops, and which is then found another way, keeps that mark. Whichever of the two lands second has to decide what such a plan gets; the concentrator example is one.
- With held reserves, a solve that stops at its time limit is not tried again without the reserves (only a proven "no plan" is). Named in the PR text for the gatekeeper.

## How to test

From `pypsa-gui/backend`, with the test environment's Python:

- `pytest tests/test_real_starts.py tests/test_real_starts_plan.py tests/test_real_starts_stored_values.py tests/test_not_compared.py tests/test_starts_flags.py tests/test_held_reserves.py tests/test_sizing_loop_uc.py tests/test_module_units.py tests/test_one_deadline.py tests/test_mip_price_readers.py`
- `python smoke/template_parity_fixture.py`, `pytest tests/test_investment_case_tripwires.py tests/test_template_names_in_engines.py`, `python tests/run_qa_drivers.py`

## Half done

Nothing in the code. The tables of the examples in `.scratch/real-starts/pr.md` are those of 6de7a992.
