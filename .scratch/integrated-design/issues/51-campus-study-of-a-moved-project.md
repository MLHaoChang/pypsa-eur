<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 51 A campus study of a moved project reads as current

Status: ready-for-agent; not urgent
Size: S
Rank: A by the rule of `open-findings.md` (out of date and not said), rare
Review: GK GridSpine, Security (it opens a file by a stored path)
Blocked by: #3374 (open), which fixes the same fault for its own check and brings the way to do it

**Fault** (GK GridSpine, 30 December, found in the review of #3374; read in the code, the lines confirmed on master by the planning lead; not run): a campus run's manifest keeps the full `network_path`. After the project's folder moved, by an import from an older app folder or a moved projects folder, that file is gone.
- `unstated_not_recorded` and `_counted_unbuilt` (`services/campus_electrical_service.py`) then answer "nothing found". The project's own `network.nc` still has the run's digest, so the run reads as current although it is from before these checks.
- Every later stage of the run refuses (`_unchanged_project`, `gridspine/drivers/campus_study.py`), because it reads the same stored path.

## What to build

One helper that gives the project's own file when it has the run's digest, used in all three places. A file with another digest is never taken. Look for further readers of `network_path` (one is at `campus_electrical_service.py`, line 1085 on master of 30 December).

## Tests, each with a mutant that fails it

Through `run_changes`, with the old path gone:
- a run with two links that may be one connection, not recorded: out of date;
- a run that counted a unit its solve did not build: out of date;
- a later stage of a moved, unchanged project runs;
- the project's file has another digest: refused and out of date as today, also when a file at the old path fits.
