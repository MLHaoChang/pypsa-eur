<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One project's study solve is served as another project's

Status: needs-triage

Expert Results can show project A's cost, objective and dispatch under project B's name. Found while reproducing issue 71. It is on master and is older than #3060.

## Steps

1. Project B has a finished, saved study and no dispatch solve. It is not resident in this process (for example, a new sign-in after a restart).
2. Open project A and run its study.
3. Load B (`GET /api/projects/B`).

`/results/objective_decomposition` and `/simulation/status` for B now answer with A's solve. Reproduced over HTTP at 9e6cfeba with A's held objective set to 999 to tell the two apart: B answered 999.0, dispatch "fresh", study "done" and not edited. B's own figure is 15642.1.

## Cause

`PyPSAService.reset_network(carry="fresh")` copies the outgoing `solver_state` and clears `STUDY_KEYS`, `RESULT_STATE_KEYS` and `SOLVE_COPY_KEYS`. `eh_study_solve` (`services/study_solve.KEY`) is in none of them, so A's solve stays in B's state. The load then restores B's own finished record from disk, and `study_solve.fallback` checks only that record: done, and not edited. Nothing ties the held solve to the run the record describes.

A project without a finished study is not affected: `fallback` needs a done record.

## Fix to weigh

- Clear the key on a fresh swap. The key needs a declared group, as `SOLVE_COPY_KEYS` has.
- Keep the study's run id (`study_solve.run_id`) with the held solve, and serve it only for the record with that id. This also covers any other path that carries the state.

The test is the steps above, with two studies of different cost. Every reader of `fallback` is affected, the results workbook included.
