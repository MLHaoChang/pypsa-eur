<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 P8b: the long run

Status: needs-info; waits for 01, #3059
Size: M
Review: GK app, Security
Blocked by: 01, #3059

**Goal:** Runs of up to 24 h that survive a restart.

**Files:** `services/solve_queue.py`, `solve_job_store.py`, `services/integrated_design/run_job.py` (new).

## Conditions

1. Own process. Progress, time estimate before the start, saved steps, resume, cancel, memory limit.
2. The design is frozen by fingerprint; an edit during the run leaves the result out of date.
3. A time limit never changes a figure; it ends as "not decided".
4. The earlier result stays readable while a new run runs, fails or is cancelled.
5. A quick estimate is labelled, never validated.
6. Number of cores in the estimate: one design of an island needs about 15 core-hours per period (calculated).

## Tests, each with a mutant that fails it

- Kill the process in the middle: resumed, the result equals an uninterrupted run bit for bit.
- Stop, crash and restart each end the attempt with a reason.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | does not differ by template |
| Data centre, staged | does not differ by template |
| Microgrid | does not differ by template |
| Microgrid, staged | longest run: the case for the time test |
| Hybrid plant | does not differ by template |
| Hydrogen | does not differ by template |
| Hydrogen, staged | does not differ by template |
| Ammonia, staged | does not differ by template |
| Concentrator, staged | does not differ by template |
