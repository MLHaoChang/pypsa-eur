<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Unknown solve settings read as "solved without them" after a save and reload

Status: needs-triage

The results pages say "The settings of this network's last solve are not known" when the dispatch came with an imported file. That answer does not survive a save and reload.

## Steps

1. Open a project and import a netCDF file that holds a solve (`POST /api/io/import/netcdf`).
2. `GET /api/simulation/status` answers `status` "idle" and `solve_settings_kept` false. Lost load answers 204, and the renewable fraction says that the settings are not known.
3. Save the project, drop it from memory (a restart does) and load it again.

The status is now "completed" with `solve_settings_kept` true. Lost load answers `voll_applied` false, adequacy answers `configured` false, and the renewable fraction gives no reason. The pages read this as a solve that had no VOLL and no target, which nobody knows.

These routes answer from the guess again: `/results/lost_load`, `/results/adequacy`, `/results/reserve_margin`, `/results/renewable_fraction`, `/results/operating_reserve` and `/results/headline_kpis` (its unserved-energy card). The Summary, Lost load, Adequacy and Reserve margin views read `solve_settings_kept` from `/simulation/status`.

An import into a blank draft had the same gap before.

## Cause

The load sets the status to "completed" for any saved network with dispatch (`routers/projects.py`). `settings_not_kept` (`routers/simulation.py`) reads "idle" as its sign that no solve is on record, and nothing saves that sign.

## Fix to weigh

Save with the project whether its solve settings are known, and restore it on load. Projects saved before that have no such mark: decide whether they keep today's answer or read as unknown.
