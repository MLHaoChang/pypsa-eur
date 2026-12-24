<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-19 The integrated run's grid checks leave out the IT load on the data centre templates

Status: ready-for-agent
Rank: open; GK GridSpine and GK A2 decide after a full run (A if a verdict changes)
Found by: the builder of issue 39 PR 2 (session_01G7qCuibeE8fGJAGEy2ywdu), from reading, 2026-12-24. Not run yet.

`_bus1_load` in `services/adequacy/sizing_loop_runner.py` and the reactive rows in `services/solver/pcs_statcom.py` read only loads on the bus right behind `grid_import` (`dc_mv`). The IT load sits one step further, behind `site_transformer` (`it_bus`). Staged data centre, 2035: 15.6 of 53.1 MW is read. So the rated power is too small, the short-circuit ratio reads too good, and the IT load's reactive power is not counted.

**Do:** 1. Run the check on both data centre templates, before and after. 2. Read all load supplied through the connection (follow the site's own links), one shared function for both places. 3. All nine templates before and after; no double count of the losses of the transformer. Search first whether E6-18's PR already covers it.

## Measured (2026-12-24, loads read from all nine templates, nothing solved yet)

Load the grid checks read, largest hour: data centre, both forms, 15.2 -> 52.5 MW; microgrid 7.5 -> 8.8 MW; microgrid staged 10.5 -> 12.1 MW (hospital). The other five don't change. The fix sits on top of issue 39 PR 2.
