# Weekly/monthly and finer step weights

- Role: builder. Session: session_01G7qCumVcRs33J6ryNkGXpM

## Tasks and PRs
- #3579 weekly/monthly steps weigh their hours: merged.
- #3602 3 h/6 h/daily steps and finer uploads (STEP-AVERAGE-1): open, branch
  `claude/fine-step-weights`, head 27a8644308c35ae3582f1fc689992d98e1d38cfa.

## Done
- All four reviews were OK at 6034c8c8ca15df5e4a568679ea8e10f08040af84.
- Batch tripwire failure fixed at 27a8644308: `services/adequacy/mc.py` imports
  `averaged_load_note` inside the function. Renewals asked from GK, second pass, Security.

## Unpublished
- Nothing of the code.

## Next step, waiting for
- GK, second pass and Security renewals and CI on 27a8644308; then `scripts/coord/premerge.sh 3602`
  and "ready for batch" to the merge lead (batch 88). No visible text changed, so no UX renewal.
- Do not merge master into the branch (merge lead).

## Later points (not fixed, from the GK comment on #3602)
- `averages_a_series` is slow with many uploaded series on hourly axes.
- `_step_hours` (excel_import.py) gives a negative weight for weekly/monthly dates out of order.
- Number time steps with an upload write a full warning at every check.
- `averaged_load_peaks` hashes the load table on every status poll, also with no upload.
- UX offered a simpler first sentence for the `time_step_weights_miscounted` warning.
- `.scratch/averaged-step-peaks/issues/01-peaks-read-averaged-steps.md` (on the PR branch).

## Local test results (at the 27a8644308 change)
- `pytest -n 6 tests/test_investment_case_tripwires.py tests/test_template_names_in_engines.py
  tests/test_integrated_design_inputs.py tests/test_fine_step_weights.py tests/test_*mc*.py
  tests/test_*import*.py tests/test_*guard*.py`: 1952 passed, 1 skipped.
- Frontend at the batch 85 join: vitest 3181 passed, `tsc -b` clean.

## Files only I should change
- None reserved.
