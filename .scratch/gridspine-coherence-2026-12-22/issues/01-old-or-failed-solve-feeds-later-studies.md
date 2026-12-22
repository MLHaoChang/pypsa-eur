<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 A kept or failed solve feeds the planning and campus studies, which then read current

Status: ready-for-agent
Size: M
Review: GK A + GK B
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/E/test_e1.py`, `test_e5b.py`; `repro/A/a7_e2e.py`
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/14, 15 (same family, other readers)

## What

After a value edit or a failed solve the project keeps its previous dispatch (intended; owner decision PG13-STALE-1 withholds *results* from such a run). The studies that read the saved `network.nc` check only that a dispatch exists:

- Planning study: with every unit cut to 100 MW and saved, the study completed, read `current`, and used a unit at 1100 MW. With demand raised 30 % after the solve, 8049 MW of load met 6192 MW of generation and the slack took 2164 MW, with no warning.
- Campus study: load 40 to 90 MW, no valid re-solve. The run was accepted, read `stale: False` and returned the 40 MW sizing. An infeasible re-solve gave the same. The investment case, control strategy, scorecard and the PSS/E and PowerFactory exports read this run.

## Fix and acceptance

Extend PG13-STALE-1 to the study starts: one "is this saved dispatch current?" check, refused with a typed "out of date, re-run" reason, at source selection, at start and at the worker's run. `provenance_graph.runs.kept_run_stale` answers it for the open project; the planning study's source is another, saved project, so the answer has to be readable from the saved file.

- [ ] An edited-and-saved project, and one whose last solve failed, are refused by both studies with a named reason (tests red on master)
- [ ] An edit the dispatch does not depend on is still accepted
- [ ] A file saved before this change, whose state cannot be known, says so and is never called current

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/gridspine_service.py:510`, `services/campus_electrical_service.py:1000, 1402, 2889`, `services/provenance_graph/runs.py`
