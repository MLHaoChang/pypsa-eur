<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December: battery rule (issue 31)

**State:** plan only (`plan.md`), no code, no PR. `prototype.py` gives the table of its section 3.

**Waiting for**

- GK A2 (14): check that B1 to B13 are in `plan.md` section 12, then GO for code. My own addition there to confirm: an import Link left out for missing outage data makes the site `connection_unknown`.
- UX (68): the two new texts for "connection not known" and "no grid connection found" (section 11). The other 17 points have the GO.
- GK app (9): plan for the fields and the API.

**First steps**

1. Merge `claude/reliability-engine-fixes-1` (#3111) into this branch: it rewrites the hour loop (`_follow_step`, `_fullest_first`) and brings `engine_revision.py`. It merges first. Its author's next PR also takes a revision number: whoever lands second takes the next free one.
2. Tests of section 7 and B8 first, then `mc.py`, `mc_zonal.py`, `link_supply.assemble_fleet`, `coupling.snapshot_hash`, `elcc.baseline_key`.
3. Fields: copy the pattern of `physical_connection` on `claude/one-connection-checks` (schemas, `process_unit.py`, asset_schema, catalogue ids, guide, `AssetFields.tsx`, generated fixtures).
4. Names: `BATTERY_USES` and `BATTERY_CODES` in #3098, fixed.
5. The list B13, the two issue files, the owner's table B10 with ranges: nine templates, the three added-battery cases, two connections of 60 MW with a load of 80 MW.

**Facts measured:** none of the nine templates sets a reserve margin; the hybrid plant is `whole_network` in `loop_scope`; the microgrid's tie has size 0, so it stays off the grid. `claude/reliability-network-wording` adds one descriptive field to `MCInputs`, no calculation.
