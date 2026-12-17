<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73 Governor VMIN above the dispatch at a zero- or low-dispatch hour

Status: needs-triage
Review: GK A
Size: S
Source: GK A (57) note on #2827 (DC 48 CC steam turbine)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

At an island hour where a gas-fired genset is dispatched below its governor's lower limit, the campus bundle still writes the typical limits. Examples are a zero-dispatch hour or a combined-cycle steam turbine below 0.15 pu of its MBASE. PSS/E initialisation then finds Pm0 outside [VMIN, VMAX]. This covers:

- the gas turbine's GGOV1 (`vmin` 0.15 from `unit_params.CONTROL_SETS`), on master since DC 48 PR1;
- the steam turbine's TGOV1, whose VMIN is the GGOV1 limit (DC 48 CC).

Decide whether the bundle leaves such a unit out of service for that hour, lowers VMIN to the dispatch (tagged assumed), or refuses the hour, and test it for both records.

## Files

`gridspine/handoff/campus_bundle.py` (`_genset_records`, `_steam_governor`), `gridspine/templates/unit_params.py`.

## Comments
