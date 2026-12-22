<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Project bundle promises "solve results", but a Guided study's results are not in it

Status: needs-triage
Severity: medium
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

After a Guided study only (no LOPF), Hand-off > Exports. "Project bundle: Network + solve results + ..." holds a `network.nc` and no `study_solve.nc`, although the project folder has one. The exported NetCDF has every `p_nom_opt` 0 and no dispatch. Re-importing the bundle was not tried. Related: template-e2e 71.

## Cause

The bundle leaves the study solve out; the network itself was never solved.

## Suggested fix

Carry `study_solve.*` in the bundle, or change the description when the project holds only a study solve.
