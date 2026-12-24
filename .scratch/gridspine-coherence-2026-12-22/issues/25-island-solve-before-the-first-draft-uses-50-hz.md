<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 An island solve before the first campus draft uses 50 Hz on a 60 Hz import

Status: needs-triage
Size: S
Review: GK A
Source: plan review of issue 13, 2026-12-22 (GridSpine gatekeeper, Q1)
Evidence: Read, not scripted
Related: 13 (the import now states its frequency on the network)

## What

`services/solver/island.py` `campus_f_hz(project_dir)` reads the frequency from the campus file only. With no campus file it returns 50. Since issue 13 a 60 Hz import carries `f_hz` 60 on the network, and the campus is drafted at 60. So an island solve run before the first draft uses 50 Hz in its RoCoF and droop rows, and one run after it uses 60. RoCoF for the same power step is 20 % higher at 60 Hz.

Drafting the campus file changes a basis that two readers record:

- `services/adequacy/front_runner.py` `study_basis` stores `f_hz=50.0` for "no campus file". After a 60 Hz draft it reads `f_hz=60.0`, so a study made before the draft reads out of date. That is correct, since the solve would now use 60, but nothing tells the user that the frequency is the reason.
- `services/results/baseline.py` `_island_sidecar` puts the same frequency in the baseline's key when the project has island settings. The baseline is solved again under the new key.

## Fix and acceptance

`campus_f_hz` falls back to the network's frequency (`gridspine.ingest.frequency.network_frequency`) when there is no campus file.

- [ ] A 60 Hz import with island settings solves its island rows at 60 Hz before any campus is drafted
- [ ] Drafting the campus at the same frequency leaves an earlier study current

## Files

Paths are relative to `pypsa-gui/backend/`.

`services/solver/island.py:200-227`, `services/adequacy/front_runner.py:97-111`, `services/results/baseline.py:283-303`
