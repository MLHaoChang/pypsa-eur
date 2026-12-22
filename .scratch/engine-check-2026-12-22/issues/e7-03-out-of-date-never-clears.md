<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-03 (B): after an edit of a load or a PV or wind unit, "out of date" never goes away, however often the user solves

Status: needs-triage
Area: E7 chain, change test

Solve a project, save any edit on the first of several elements that have an hourly profile (an edit that changes nothing is enough), solve again. The project flow still reads "stale" after that solve and after every later one. The mark goes away without a solve once the project is loaded from disk again. The figures themselves are right: they equal those of a fresh project with the same input. The user is told to solve again for ever, and learns to ignore the mark.

| Template | Edited | Solved, edited, solved, solved |
|---|---|---|
| microgrid | `pv_plant`; load `residential` | fresh, stale, **stale, stale** |
| microgrid | `wind_turbines`; `island_battery` | fresh, stale, fresh, fresh |
| data centre | load `it_load` | fresh, stale, **stale, stale** |
| data centre | `genset_1`; `grid_import`; `rooftop_pv` | fresh, stale, fresh, fresh |
| power producer | `wind_farm` | fresh, stale, **stale, stale** |
| power producer | `pv_plant`; `grid_export` | fresh, stale, fresh, fresh |

**Seen in** the project flow (both kinds of mode read it) and the hub study's `inputs_freshness` (`network_changed` directly after its own run). The results workbook and `/api/simulation/status` read "fresh" at the same moment, so the app contradicts itself.

**Reproduce.** `harness/e7_stuck.py`.

**Cause.** An edit removes the row and adds it at the end, so the profile table's columns change order ([residential, hospital] becomes [hospital, residential]). The solve records its fingerprint in that order; the solve then writes the profiles back in the old order. The fingerprint hashes the columns as they lie (`services/workflow_tools.py`, `_walk_digests`, the `dynamic` tables), so the same values give 926f6a71 before and 7b4ea06f after.

**Fix.** Hash each profile table in a fixed order (the order of the component's own index, or by name), as a new recipe in front of the list, since recorded digests are pinned. Test: the three rows in bold.
