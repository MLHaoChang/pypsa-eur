<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# S4 mutants (base be4a8899, target test_p3_resolution_evidence.py), 2026-12-01

- assistant_tasks.py: 6 run, 6 killed.
- loop.py: 10 run, 6 killed, 4 survived. Each was then checked by hand (re-checked 2026-12-01 at 81bf10a4, where :4664 is now :4666 and :4892 is now :4899):
  - :4664 `and` → `or`: killed by test_a_tasked_read_step_gets_no_write_block (added).
  - :4664 the `write_note` operand dropped (`if task_ticket is not None:`): killed by the same test (added). A tasked read step then runs a write read-back, so `reads` is not empty.
  - :4892 `write_block or project_write(...)` → `write_block`: killed by test_an_untasked_write_still_gets_its_projected_block (added).
  - :4664 the `task_ticket` operand dropped: equivalent. With no ticket the block is computed early, and the projection reuses the same value; finish_step(None) returns None.

## outcomes.py export read-back fix (CI shard 6/8 at 07a03045), 2026-12-01

Targets: test_p3_file_outcomes.py::test_outcomes_match_fills_only_a_missing_series_with_its_default
and ::test_an_export_of_a_series_at_its_default_is_completed.
- First run: 8 mutants. The unit test killed `a.assign` → pass, `b.assign` → pass and both `attr in defaults.index` flips. The export test killed the same less `a.assign`.
- The 4 survivors were all in the `reindex` block for a side with no index. pypsa keys every series by the snapshots, so that block was dead: it was removed (68079bc2), not tested.
- `a.assign` → pass survives the export test only, because the file side is the one that lacks the column. The unit test kills it in both directions.
