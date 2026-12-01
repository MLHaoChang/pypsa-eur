<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# S4 mutants (base be4a8899, target test_p3_resolution_evidence.py), 2026-12-01

- assistant_tasks.py: 6 run, 6 killed.
- loop.py: 10 run, 6 killed, 4 survived. Each was then checked by hand:
  - :4664 `and` → `or`, and the `write_note` operand dropped: killed by test_a_tasked_read_step_gets_no_write_block (added).
  - :4892 `write_block or project_write(...)` → `write_block`: killed by test_an_untasked_write_still_gets_its_projected_block (added).
  - :4664 the `task_ticket` operand dropped: equivalent. With no ticket the block is computed early, and the projection reuses the same value; finish_step(None) returns None.
