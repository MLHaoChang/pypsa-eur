# The Monte Carlo run and the ELCC candidates may leave out what a study built

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code reading (not reproduced)

## What to check

After a study with no dispatch solve, `POST /results/mc` (`services/adequacy/mc_loop_runner.py`, its `get_network()` read) and `GET /results/mc/elcc_candidates` (`routers/results.py`, `get_mc_elcc_candidates`) read the live network, where a unit the study built has no size. Findings 02 and 08 moved the FMECA, the COPT and the workbook to the study's own solve through `study_solve.read_pair`; these two were left out by agreement with GK A (V5).

The contingency sweep (`POST /results/fmea_sweep`) read the live network too; it was fixed with findings 02 and 08.

## Suggested fix

Reproduce first. If confirmed, read the network and its config through `study_solve.read_pair`, and name the units left out when the study is out of date (`study_solve.left_out`).
